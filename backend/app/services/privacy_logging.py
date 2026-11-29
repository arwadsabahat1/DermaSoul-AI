"""Keep useful stack locations without serialising exception values or local variables."""
import logging
import traceback


class PrivacyFormatter(logging.Formatter):
    def formatException(self, exc_info):
        exception_type, _, stack = exc_info
        frames = traceback.extract_tb(stack)
        locations = [f"  {frame.filename}:{frame.lineno} in {frame.name}" for frame in frames]
        return "Exception: " + exception_type.__name__ + " (values omitted)\n" + "\n".join(locations)

    def format(self, record):
        # Other handlers may already have cached an unsafe exception rendering on this record.
        safe = logging.makeLogRecord(record.__dict__.copy())
        safe.exc_text = None
        return super().format(safe)
