"""The Home Assistant side of the IL consumer: entities, the registry, discovery offers and dispatcher signals.
What the messages mean is `core.model.IlModel`'s business; this class is its `Sink`."""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from enum import StrEnum
from typing import Any

from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import discovery_flow
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import translation
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN, EVENT_COMMAND_REJECTED
from .core import Descriptor, Device, EntitySpec, IlModel
from .core.model import Aliases
from .core.transport import Transport
from .mqtt_transport import HaMqttTransport

__all__ = ["Device", "IlHub", "event_signal", "signal"]


# what a user set on an entity, which the entity it moves to takes over (with its `options` and a device class the
# new platform knows; see `IlHub._carry_moved_entities`)
CARRIED_SETTINGS = ("aliases", "area_id", "categories", "disabled_by", "hidden_by", "icon", "labels", "name")
# the user's device class kept, in the integration's own options, on an entry whose platform cannot take it, and
# the class that entry had when it was parked there
PARKED_DEVICE_CLASS = "moved_device_class"
PARKED_OVER = "moved_device_class_over"


def device_classes(platform: str) -> set[str]:
    """The device classes Home Assistant's `platform` domain knows (its `*DeviceClass` enums); none when the domain
    has none or is not loaded."""
    module = sys.modules.get(f"homeassistant.components.{platform}")
    return {member.value for name in dir(module) if name.endswith("DeviceClass")
            and isinstance(enum := getattr(module, name), type) and issubclass(enum, StrEnum) for member in enum}


def signal(device_id: str) -> str:
    return f"{DOMAIN}_update_{device_id}"


def event_signal(device_id: str, prop: str) -> str:
    """One dispatch per occurrence of an `event` property; the arguments are its kind and data."""
    return f"{DOMAIN}_event_{device_id}_{prop}"


class IlHub:
    def __init__(
        self,
        hass: HomeAssistant,
        il_prefix: str,
        offline_grace: int,
        aliases: Aliases,
        auto_add: bool = True,
        allowed: set[str] | None = None,
        transport: Transport | None = None,
        platform: str = DOMAIN,
        entry_id: str | None = None,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.transport: Transport = transport or HaMqttTransport(hass)
        self.platform = platform
        """The integration domain the entities are registered under (`ildevice`, or a host that embeds this)."""
        self.options: dict = {}
        """The entry options this hub runs with (set by the integration, to tell what a change needs)."""
        self.model = IlModel(
            self.transport,
            self,
            self._call_later,
            il_prefix=il_prefix,
            offline_grace=offline_grace,
            aliases=aliases,
            auto_add=auto_add,
            allowed=allowed,
        )
        self._adders: dict[str, Callable] = {}
        self._named: set[str] = set()
        self._pending: defaultdict[str, list] = defaultdict(list)

    def _call_later(self, delay: float, fn: Callable[[], None]) -> CALLBACK_TYPE:
        @callback
        def fire(_now) -> None:
            fn()

        return async_call_later(self.hass, delay, fire)

    # ---- the model's view --------------------------------------------------------------

    @property
    def devices(self) -> dict[str, Device]:
        return self.model.devices

    @property
    def il_prefix(self) -> str:
        return self.model.il_prefix

    def source_up(self, dev: Device) -> bool:
        return self.model.source_up(dev)

    async def async_start(self) -> None:
        await self.model.start()

    async def async_stop(self) -> None:
        await self.model.stop()

    async def async_set_allowed(self, allowed: set[str]) -> None:
        await self.model.set_allowed(allowed)

    # ---- platforms ---------------------------------------------------------------------

    def register_platform(self, platform: str, add_entities: Callable) -> None:
        """A platform module is ready: hand it the entities that were waiting for it."""
        self._adders[platform] = add_entities
        waiting = self._pending.pop(platform, [])
        if waiting:
            add_entities(waiting)

    def _add(self, platform: str, entity) -> None:
        adder = self._adders.get(platform)
        if adder is None:
            self._pending[platform].append(entity)
        else:
            adder([entity])

    # ---- Sink --------------------------------------------------------------------------

    def discovered(self, desc: Descriptor) -> None:
        """A device the user has not added: offer it (add / ignore) instead of creating it."""
        discovery_flow.async_create_flow(
            self.hass,
            DOMAIN,
            context={"source": SOURCE_INTEGRATION_DISCOVERY},
            data={"entry_id": self.entry_id, "device_id": desc.id, "label": desc.display_name, "model": desc.model or ""},
        )

    def withdrawn(self, device_id: str) -> None:
        for flow in self.hass.config_entries.flow.async_progress_by_handler(DOMAIN):
            if flow["context"].get("unique_id") == device_id:
                self.hass.config_entries.flow.async_abort(flow["flow_id"])

    async def replacing(self, known: Device) -> None:
        await self._drop_entities(known)

    def translates_name(self, platform: str, key: str) -> bool:
        """Whether the integration's English translations name entity.<platform>.<key>: Home Assistant then names
        the entity (and makes its entity id) from them, which it does only when `_attr_name` is not set."""
        return f"component.{self.platform}.entity.{platform}.{key}.name" in self._named

    async def ready(self, dev: Device, known: Device | None) -> None:
        from .entity import ENTITY_CLASSES

        self._named = set(await translation.async_get_translations(self.hass, "en", "entity", [self.platform]))
        # a spec that is gone from the new plan leaves the registry too
        if known is not None:
            kept = {s.unique_id for s in dev.specs}
            self._forget_entities(s for s in known.specs if s.unique_id not in kept)
        start_disabled = self._carry_moved_entities(dev)
        for spec in dev.specs:
            entity = ENTITY_CLASSES[spec.platform](self, dev, spec)
            # only for an entity registered now: Home Assistant keeps the user's later choice (N-3)
            if spec.unique_id in start_disabled or not spec.enabled_default:
                entity._attr_entity_registry_enabled_default = False
            dev.entities.append(entity)
            self._add(spec.platform, entity)

    async def removed(self, dev: Device) -> None:
        await self._drop_entities(dev)
        self._forget_entities(dev.specs)
        self._forget_device(dev.desc.id)

    def values_changed(self, dev: Device) -> None:
        async_dispatcher_send(self.hass, signal(dev.desc.id))

    def event(self, dev: Device, prop: str, kind: str, data: Mapping[str, Any]) -> None:
        async_dispatcher_send(self.hass, event_signal(dev.desc.id, prop), kind, data)

    def rejected(self, dev: Device, data: dict) -> None:
        self.hass.bus.async_fire(EVENT_COMMAND_REJECTED, data)

    async def _drop_entities(self, dev: Device) -> None:
        entities, dev.entities = dev.entities, []
        for entity in entities:
            if entity.hass is not None:
                await entity.async_remove()

    def _forget_device(self, device_id: str) -> None:
        """The producer withdrew the device: its registry entry goes too, not only its entities."""
        if self.entry_id is None:
            return
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(registry, self.entry_id):
            if (self.platform, device_id) in device.identifiers:
                registry.async_remove_device(device.id)

    def _carry_moved_entities(self, dev: Device) -> set[str]:
        """A property planned on another platform than before (a text that is now a `time`, a text that became read
        only) keeps its unique id, but the registry keys an entity by platform too: the old entry would stay behind,
        unavailable, and the new entity would start with a new entity id and none of the user's settings. Before the
        entities are added, the planned platform's entry takes the old one's entity id (under its own platform, when
        free), settings and options, and the old entry goes.

        Only this device's entries move, and only onto a planned entry that is not there yet. With both there, both
        may carry the user's settings and which one was in use last is recorded nowhere (a descriptor replayed at a
        start can be older than the registry), so neither one's settings change and neither is removed; the old one
        stays, unavailable, for the user to delete. The one exception keeps a working control: a planned entry the
        integration disabled (this integration never does) is enabled when the old one was enabled, as if the user
        had enabled it, which Home Assistant follows with its usual delayed reload of the config entry. Several old
        entries (left beside each other on other platforms) are the same ambiguity, so none is chosen and none goes:
        the new entity starts on its own, disabled when every one of them is disabled (the one setting they agree
        on whichever was in use). A known limit: when Home Assistant holds an earlier deleted entry of the planned
        platform, it restores that entry as it keeps it, which can be enabled. Returns the unique ids whose new
        entity starts disabled.

        The options follow the old entry exactly, also where Home Assistant restored others from an earlier deleted
        entry of the planned platform, which it does not in every version. They include the old platform's own
        (a sensor's unit, say), which the new entity ignores but which come back with a move back. Only the planned
        platform's own options are kept when the old entry has none for it. A device class the user set moves along
        when the planned platform knows it, and so does having none."""
        devices = dr.async_get(self.hass)
        entry_ids = ([self.entry_id] if self.entry_id is not None
                     else [entry.entry_id for entry in self.hass.config_entries.async_entries(self.platform)])
        device = next((d for entry_id in entry_ids for d in dr.async_entries_for_config_entry(devices, entry_id)
                       if (self.platform, dev.desc.id) in d.identifiers), None)
        if device is None:
            return set()
        registry = er.async_get(self.hass)
        planned = {spec.unique_id: spec.platform for spec in dev.specs}
        sources: dict[str, list[er.RegistryEntry]] = {}
        for old in er.async_entries_for_device(registry, device.id, include_disabled_entities=True):
            if old.platform == self.platform and planned.get(old.unique_id) not in (None, old.domain):
                sources.setdefault(old.unique_id, []).append(old)
        start_disabled: set[str] = set()
        for unique_id, olds in sources.items():
            platform = planned[unique_id]
            enabled = [old for old in olds if old.disabled_by is None]
            if current_id := registry.async_get_entity_id(platform, self.platform, unique_id):
                current = registry.async_get(current_id)
                if (current.device_id == device.id and enabled
                        and current.disabled_by is er.RegistryEntryDisabler.INTEGRATION):
                    registry.async_update_entity(current_id, disabled_by=None)
                continue
            if len(olds) > 1:
                if not enabled:
                    start_disabled.add(unique_id)
                continue
            old = olds[0]
            object_id = old.entity_id.split(".", 1)[1]
            config_entry = (self.hass.config_entries.async_get_entry(old.config_entry_id)
                            if old.config_entry_id else None)
            current_id = registry.async_get_or_create(
                platform, self.platform, old.unique_id, config_entry=config_entry, device_id=device.id,
                suggested_object_id=object_id,
            ).entity_id
            changes: dict = {key: getattr(old, key) for key in CARRIED_SETTINGS}
            # the user's class, or the one parked on an entry of a platform that could not take it while that
            # entry's own class is still what it was when parked (a class changed there since is the user's)
            own_before = old.options.get(self.platform, {})
            parked = own_before.get(PARKED_DEVICE_CLASS)
            if parked is not None and old.device_class == own_before.get(PARKED_OVER):
                device_class = parked
            else:
                device_class = old.device_class
            carried = device_class is None or device_class in device_classes(platform)
            if carried:
                changes["device_class"] = device_class  # None too: no override, also over a restored one
            target = f"{platform}.{object_id}"
            free = not registry.async_is_registered(target) and self.hass.states.async_available(target)
            if current_id != target and free:
                changes["new_entity_id"] = target
            current_id = registry.async_update_entity(current_id, **changes).entity_id
            for domain in {*old.options, *registry.async_get(current_id).options}:
                if domain in old.options or domain != platform:
                    registry.async_update_entity_options(current_id, domain, old.options.get(domain))
            own = {k: v for k, v in own_before.items() if k not in (PARKED_DEVICE_CLASS, PARKED_OVER)}
            if not carried:
                own[PARKED_DEVICE_CLASS] = device_class
                own[PARKED_OVER] = registry.async_get(current_id).device_class
            if own != dict(own_before):
                registry.async_update_entity_options(current_id, self.platform, own or None)
            registry.async_remove(old.entity_id)
        return start_disabled

    def _forget_entities(self, specs: Iterable[EntitySpec]) -> None:
        registry = er.async_get(self.hass)
        for spec in specs:
            if entity_id := registry.async_get_entity_id(spec.platform, self.platform, spec.unique_id):
                registry.async_remove(entity_id)
