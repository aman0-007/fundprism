from datetime import date

from pydantic import BaseModel


class DatedValue(BaseModel):
    date: date
    value: float
