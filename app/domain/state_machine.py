from datetime import datetime, timezone
from typing import Dict, Tuple, Optional
from app.domain.enums import FaultStateEnum, TriggerType
from app.domain.models import TriggerEvaluation

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

class HysteresisStateMachine:
    """
    Deterministic 5-Trigger Fault Detection State Engine with Hysteresis:
    - 4 States: HEALTHY, SUSPECT, CONFIRMED, RESOLVED
    - Confirmation Hysteresis: Requires 3 consecutive failed cycles to transition SUSPECT -> CONFIRMED.
    - Resolution Hysteresis: Requires 2 consecutive healthy cycles to transition CONFIRMED -> RESOLVED.
    - Transient Suppression: Flaps returning healthy before 3 failed cycles return to HEALTHY.
    """

    def __init__(self, failures_to_confirm: int = 3, healthy_to_resolve: int = 2):
        self.failures_to_confirm = failures_to_confirm
        self.healthy_to_resolve = healthy_to_resolve

    def create_initial_evaluation(self, trigger_type: TriggerType) -> TriggerEvaluation:
        now = utcnow()
        return TriggerEvaluation(
            trigger_type=trigger_type,
            current_state=FaultStateEnum.HEALTHY,
            consecutive_failures=0,
            consecutive_healthy=0,
            last_evaluated=now,
            last_state_change=now,
            detail_message="Initial state initialized as HEALTHY"
        )

    def transition(
        self,
        eval_record: TriggerEvaluation,
        is_healthy: bool,
        detail: str = ""
    ) -> Tuple[TriggerEvaluation, bool]:
        """
        Processes one monitoring cycle for a given trigger evaluation.
        Returns:
            (updated_evaluation, state_changed: bool)
        """
        now = utcnow()
        prev_state = eval_record.current_state
        next_state = prev_state

        if is_healthy:
            eval_record.consecutive_failures = 0
            eval_record.consecutive_healthy += 1

            if prev_state == FaultStateEnum.HEALTHY:
                next_state = FaultStateEnum.HEALTHY

            elif prev_state == FaultStateEnum.SUSPECT:
                # Transient flap resolved before reaching confirmation threshold
                next_state = FaultStateEnum.HEALTHY

            elif prev_state == FaultStateEnum.CONFIRMED:
                # Needs 2 consecutive healthy cycles to resolve
                if eval_record.consecutive_healthy >= self.healthy_to_resolve:
                    next_state = FaultStateEnum.RESOLVED
                else:
                    next_state = FaultStateEnum.CONFIRMED

            elif prev_state == FaultStateEnum.RESOLVED:
                # From resolved, subsequent healthy cycles return fully to HEALTHY
                next_state = FaultStateEnum.HEALTHY

        else:
            # Unhealthy probe observed
            eval_record.consecutive_healthy = 0
            eval_record.consecutive_failures += 1

            if prev_state == FaultStateEnum.HEALTHY:
                # First failure moves to SUSPECT
                next_state = FaultStateEnum.SUSPECT

            elif prev_state == FaultStateEnum.SUSPECT:
                # Check confirmation threshold
                if eval_record.consecutive_failures >= self.failures_to_confirm:
                    next_state = FaultStateEnum.CONFIRMED
                else:
                    next_state = FaultStateEnum.SUSPECT

            elif prev_state == FaultStateEnum.CONFIRMED:
                # Remains confirmed
                next_state = FaultStateEnum.CONFIRMED

            elif prev_state == FaultStateEnum.RESOLVED:
                # Re-occurrence of fault moves back to SUSPECT
                next_state = FaultStateEnum.SUSPECT

        state_changed = (next_state != prev_state)
        eval_record.current_state = next_state
        eval_record.last_evaluated = now
        eval_record.detail_message = detail
        if state_changed:
            eval_record.last_state_change = now

        return eval_record, state_changed

    @staticmethod
    def compute_overall_device_state(evaluations: Dict[TriggerType, TriggerEvaluation]) -> FaultStateEnum:
        """
        Computes aggregate state of a device across all 5 triggers:
        - If any trigger is CONFIRMED -> device is CONFIRMED
        - Else if any is SUSPECT -> device is SUSPECT
        - Else if any is RESOLVED -> device is RESOLVED
        - Else -> device is HEALTHY
        """
        states = [e.current_state for e in evaluations.values()]
        if FaultStateEnum.CONFIRMED in states:
            return FaultStateEnum.CONFIRMED
        if FaultStateEnum.SUSPECT in states:
            return FaultStateEnum.SUSPECT
        if FaultStateEnum.RESOLVED in states:
            return FaultStateEnum.RESOLVED
        return FaultStateEnum.HEALTHY
