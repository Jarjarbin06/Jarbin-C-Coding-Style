def fetch_rows(table, keys):
    """Fetch rows from a table.

    Args
        table: An open table.
    """
    return table.rows


def fetch_columns(table, keys):
    """Fetch columns from a table.

    Args:
      table: An open table.
    Raises:
          the table cannot be read.
    """
    return table.columns
