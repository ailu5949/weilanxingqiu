from dataclasses import dataclass


@dataclass(frozen=True)
class BattleSnapshot:
    coins: int
    summon_cost: int
    upgrade_cost: int
    hero_count: int
    unlocked_slots: int
    occupied_slots: int
    merge_available: bool


def choose_battle_action(snapshot: BattleSnapshot) -> str:
    can_upgrade = snapshot.coins >= snapshot.upgrade_cost
    can_summon = (
        snapshot.coins >= snapshot.summon_cost
        and snapshot.occupied_slots < snapshot.unlocked_slots
    )

    if snapshot.merge_available:
        return "merge"
    if can_upgrade and snapshot.summon_cost > snapshot.upgrade_cost:
        return "upgrade"
    if snapshot.hero_count < 5 and can_summon:
        return "summon"
    if can_upgrade:
        return "upgrade"
    return "wait"
