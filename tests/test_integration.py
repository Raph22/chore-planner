"""Exercise the integration with real Home Assistant config entries and entities."""

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def setup_chore_planner(hass, task_data=None, options=None):
    """Create and load the integration, optionally with one task."""
    subentries = []
    if task_data is not None:
        subentries.append(
            {
                "data": task_data,
                "subentry_type": "task",
                "title": task_data["title"],
                "unique_id": None,
            }
        )
    entry = MockConfigEntry(
        domain="chore_planner",
        data={},
        title="Chore Planner",
        unique_id="chore_planner",
        subentries_data=subentries,
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_empty_integration_loads_and_registers_services(hass):
    """Initial setup creates the hub and all eight actions."""
    entry = await setup_chore_planner(hass)
    assert entry.runtime_data.coordinator.data == {}
    assert len(hass.services.async_services()["chore_planner"]) == 8
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert {entity.domain for entity in entities} == {"calendar", "sensor"}
    assert len(entities) == 3


async def test_button_completion_survives_immediate_reload(hass):
    """A real button press followed by reload keeps completed once-tasks done."""
    entry = await setup_chore_planner(
        hass,
        {
            "title": "Bathroom",
            "frequency_type": "once",
            "next_due": dt_util.now().date().isoformat(),
        },
    )
    task_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    button_id = registry.async_get_entity_id(
        "button", "chore_planner", f"chore_planner_{task_id}_mark_done"
    )
    assert button_id is not None
    await hass.services.async_call("button", "press", {"entity_id": button_id}, blocking=True)
    assert entry.runtime_data.store.get_runtime_state(task_id)["next_due"] is None
    assert len(entry.runtime_data.store.get_history(task_id)) == 1

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.store.get_runtime_state(task_id)["next_due"] is None
    assert len(entry.runtime_data.store.get_history(task_id)) == 1
    due_id = registry.async_get_entity_id(
        "binary_sensor", "chore_planner", f"chore_planner_{task_id}_due"
    )
    assert hass.states.get(due_id).state == "off"


@pytest.mark.parametrize("action", ["complete_task", "skip_task", "press"])
async def test_fixed_task_keeps_weekday_after_repeated_snoozes(hass, freezer, action):
    freezer.move_to("2026-10-19T12:00:00+00:00")
    entry = await setup_chore_planner(
        hass,
        {
            "title": "Bins",
            "frequency_type": "weekly",
            "scheduling_mode": "fixed",
            "next_due": "2026-10-19",
        },
    )
    task_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    due_id = registry.async_get_entity_id(
        "binary_sensor", "chore_planner", f"chore_planner_{task_id}_due"
    )

    for snooze_until in ("2026-10-20", "2026-10-21"):
        await hass.services.async_call(
            "chore_planner",
            "snooze_task",
            {"entity_id": due_id, "snooze_until": snooze_until},
            blocking=True,
        )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.coordinator.data[task_id].next_due == "2026-10-21"

    freezer.move_to("2026-10-21T12:00:00+00:00")
    if action == "press":
        button_id = registry.async_get_entity_id(
            "button", "chore_planner", f"chore_planner_{task_id}_mark_done"
        )
        await hass.services.async_call("button", action, {"entity_id": button_id}, blocking=True)
    else:
        await hass.services.async_call(
            "chore_planner", action, {"entity_id": due_id}, blocking=True
        )

    state = entry.runtime_data.store.get_runtime_state(task_id)
    assert state["next_due"] == "2026-10-26"
    assert state.get("snoozed_from") is None


async def test_priority_edit_preserves_recent_completion(hass):
    """A subentry-triggered reload must keep recent history and runtime dates."""
    entry = await setup_chore_planner(
        hass,
        {
            "title": "Bathroom",
            "frequency_type": "weekly",
            "assignees": ["person.alice", "person.bob"],
        },
    )
    task_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    button_id = registry.async_get_entity_id(
        "button", "chore_planner", f"chore_planner_{task_id}_mark_done"
    )
    priority_id = registry.async_get_entity_id(
        "select", "chore_planner", f"chore_planner_{task_id}_priority"
    )
    await hass.services.async_call("button", "press", {"entity_id": button_id}, blocking=True)
    next_due = entry.runtime_data.store.get_runtime_state(task_id)["next_due"]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": priority_id, "option": "1"}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.subentries[task_id].data["priority"] == 1
    assert entry.runtime_data.store.get_runtime_state(task_id)["next_due"] == next_due
    assert entry.runtime_data.store.get_runtime_state(task_id)["current_assignee"] == "person.bob"
    assert len(entry.runtime_data.store.get_history(task_id)) == 1


async def test_task_service_lifecycle_with_subentry_reloads(hass, hass_storage):
    """Create, complete, edit and remove through registered HA services."""
    entry = await setup_chore_planner(
        hass, options={"default_priority": 1, "default_assignment_strategy": "fixed"}
    )
    await hass.services.async_call(
        "chore_planner",
        "add_task",
        {"title": "Bathroom", "frequency_type": "weekly"},
        blocking=True,
    )
    await hass.async_block_till_done()
    task_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    assert entry.subentries[task_id].data["priority"] == 1
    assert entry.subentries[task_id].data["assignment_strategy"] == "fixed"
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 7
    next_due_id = registry.async_get_entity_id(
        "sensor", "chore_planner", f"chore_planner_{task_id}_next_due"
    )
    due_id = registry.async_get_entity_id(
        "binary_sensor", "chore_planner", f"chore_planner_{task_id}_due"
    )
    await hass.services.async_call(
        "chore_planner", "complete_task", {"entity_id": next_due_id}, blocking=True
    )
    next_due = entry.runtime_data.store.get_runtime_state(task_id)["next_due"]
    assert len(entry.runtime_data.store.get_history(task_id)) == 1
    await hass.services.async_call(
        "chore_planner",
        "update_task",
        {"entity_id": due_id, "title": "Bathroom updated"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert entry.subentries[task_id].title == "Bathroom updated"
    assert entry.runtime_data.store.get_runtime_state(task_id)["next_due"] == next_due
    assert len(entry.runtime_data.store.get_history(task_id)) == 1
    await hass.services.async_call(
        "chore_planner", "remove_task", {"entity_id": due_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.subentries == {}
    assert entry.runtime_data.store.get_runtime_state(task_id) == {}
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 3

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert "chore_planner" not in hass_storage
