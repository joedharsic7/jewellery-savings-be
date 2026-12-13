from enum import Enum


class PaymentStatus(str, Enum):
    """Lifecycle status of an individual monthly installment."""

    UPCOMING = "upcoming"
    DUE_TODAY = "due_today"
    OVERDUE = "overdue"
    PAID = "paid"


class ConfirmationSource(str, Enum):
    """How a payment confirmation was recorded."""

    MANUAL = "manual"
    NOTIFICATION_LISTENER = "notification_listener"


class CalendarIndicator(str, Enum):
    """Visual color indicator rendered on the monthly calendar."""

    GREEN = "green"    # Payment completed
    RED = "red"        # Missed / overdue payment
    ORANGE = "orange"  # Due today
    BLUE = "blue"      # Next upcoming payment
    GREY = "grey"      # Future scheduled months beyond next upcoming
