import logging

import pyblish

log = logging.getLogger(__name__)
log.setLevel(logging.DEBUG)


def get_unique_bin_name(bin_names, new_name):
    """Gets all bin names and if 'name' is present in them, increases
    suffix by 1 (eg. creates unique sequence name - for Loader)

    Args:
        bins (list[str]): of strings, names only
        new_name (string):  checked value

    Returns:
        (string): name_00X (without version)
    """
    name_occurences = {}
    for bin_name in bin_names:
        name, _, ordinal_number = bin_name.rpartition('_')
        name_occurences[name] = ordinal_number
    occurrence = name_occurences.get(new_name, 0)
    try:
        occurrence = int(occurrence)
    except TypeError:
        occurrence = 0

    return "{}_{:0>3d}".format(new_name, occurrence + 1)


def find_close_plugin(close_plugin_name, log):
    if close_plugin_name:
        plugins = pyblish.api.discover()
        for plugin in plugins:
            if plugin.__name__ == close_plugin_name:
                return plugin

    log.debug("Close plugin not found, app might not close.")


def publish_in_test(log, close_plugin_name=None):
    """Loops through all plugins, logs to console. Used for tests.

    Args:
        log (Logger)
        close_plugin_name (Optional[str]): Name of plugin with responsibility
            to close application.
    """

    # Error exit as soon as any error occurs.
    error_format = "Failed {plugin.__name__}: {error} -- {error.traceback}"
    close_plugin = find_close_plugin(close_plugin_name, log)

    for result in pyblish.util.publish_iter():
        for record in result["records"]:
            # Why do we log again? pyblish logger is logging to stdout...
            log.info("{}: {}".format(result["plugin"].label, record.msg))

        if not result["error"]:
            continue

        # QUESTION We don't break on error?
        error_message = error_format.format(**result)
        log.error(error_message)
        if close_plugin:  # close host app explicitly after error
            context = pyblish.api.Context()
            try:
                close_plugin().process(context)
            except Exception as exp:
                print(exp)
