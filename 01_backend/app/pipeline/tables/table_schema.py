# File: backend\app\pipeline\tables\table_schema.py
from pydantic import BaseModel, RootModel, model_validator
from typing import List, Dict, Any


class TableColumnSchema(BaseModel):
    name: str
    x_center: float
    x_start: float
    x_end: float


class TableRowSchema(RootModel[Dict[str, str | float | int | None]]):
    pass


class TableSchema(BaseModel):
    columns: List[str]
    rows: List[TableRowSchema]

    @model_validator(mode="before")
    @classmethod
    def normalize_columns(cls, data: Any) -> Any:
        if isinstance(data, dict) and "columns" in data:
            raw_cols = data["columns"]
            if isinstance(raw_cols, list):
                normalized = []
                for col in raw_cols:
                    if isinstance(col, dict) and "name" in col:
                        normalized.append(str(col["name"]))
                    elif isinstance(col, dict) and "label" in col:
                        normalized.append(str(col["label"]))
                    else:
                        normalized.append(str(col))
                data["columns"] = normalized
        return data