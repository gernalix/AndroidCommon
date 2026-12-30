CREATE TRIGGER {name} BEFORE {event} ON {table} WHEN {invalid}
                                BEGIN SELECT RAISE(ABORT, 'Integer milliseconds required'); END
