"""Errors that are the site author's to fix: the CLI prints them without a traceback."""


class PagekitError(Exception):
    pass


class ConfigError(PagekitError):
    pass


class FrontMatterError(PagekitError):
    pass


class TemplateError(PagekitError):
    pass


class BuildError(PagekitError):
    pass
