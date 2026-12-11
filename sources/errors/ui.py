class JobRefused(Exception):
    """
        A job cannot be submitted now (an update runs, ui/02 section 4).
        (Exception)
    """


class ConsoleRefused(Exception):
    """
        A console line cannot run (`jccs ui` inside the UI, empty line, bad quoting).
        (Exception)
    """
