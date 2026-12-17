"""What stops a command. Library code raises NbenchError, or an error of its
own made of it (QueryError, HistoryError, JobError); the command line says
`nbench: MESSAGE` and exits 1."""


class NbenchError(Exception):
    """A command that cannot go on; the message says why."""
