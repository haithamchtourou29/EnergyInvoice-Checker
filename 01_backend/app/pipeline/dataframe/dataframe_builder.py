# File: backend\app\pipeline\dataframe\dataframe_builder.py
import pandas as pd


class DataFrameBuilder:

    @staticmethod
    def build(texts):

        rows = []

        for idx, item in enumerate(texts):
            if isinstance(item, dict):
                row = {"line_id": idx}
                row.update(item)
                rows.append(row)
            else:
                rows.append(
                    {
                        "line_id": idx,
                        "text": item
                    }
                )

        return pd.DataFrame(rows)