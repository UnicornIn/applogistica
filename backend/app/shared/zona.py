"""La hora de Colombia: las fechas que lee una persona van en esta zona, no en UTC."""

from datetime import timedelta, timezone

ZONA = timezone(timedelta(hours=-5), "COT")  # Colombia no cambia de horario
