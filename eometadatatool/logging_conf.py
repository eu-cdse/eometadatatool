import logging.config
from typing import Literal

from rich.console import Console
from rich.markup import escape


class _MarkupSafeFormatter(logging.Formatter):
    """Escape rich markup in messages and tracebacks, keeping the format's own markup.

    Log messages routinely contain square brackets (multi-value XPath queries such as
    '[/root/item/text()]'), which rich would otherwise parse as closing tags.
    """

    def formatMessage(self, record: logging.LogRecord) -> str:  # noqa: N802
        record.message = escape(record.message)
        return super().formatMessage(record)

    def formatException(self, ei) -> str:  # noqa: N802
        return escape(super().formatException(ei))

    def formatStack(self, stack_info: str) -> str:  # noqa: N802
        return escape(super().formatStack(stack_info))


def configure_logging(log_level: Literal['DEBUG', 'INFO', 'WARNING']) -> None:
    logging.config.dictConfig({
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'default': {
                '()': _MarkupSafeFormatter,
                'format': '[dark_red]%(name)s[/] %(message)s',
                'datefmt': '%Y-%m-%d %H:%M:%S',
            },
        },
        'handlers': {
            'default': {
                'formatter': 'default',
                'class': 'rich.logging.RichHandler',
                'console': Console(stderr=True),
                'omit_repeated_times': False,
                'markup': True,
            },
        },
        'loggers': {
            'root': {'handlers': ['default'], 'level': log_level},
            **{
                # reduce logging verbosity of some modules
                module: {'handlers': [], 'level': 'INFO'}
                for module in (
                    'botocore',
                    'hpack',
                    'httpx',
                    'httpcore',
                )
            },
        },
    })
