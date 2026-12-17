#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""What stops a command. Library code raises NbenchError, or an error of its
own made of it (QueryError, HistoryError, JobError); the command line says
`nbench: MESSAGE` and exits 1."""


class NbenchError(Exception):
    """A command that cannot go on; the message says why."""
