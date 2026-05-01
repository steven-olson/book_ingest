from datetime import datetime
from logging import getLogger

logger = getLogger("Timer")

def timer(_callable):
    def wrapper(*args, **kwargs):
        start = datetime.utcnow()
        result = _callable(*args, **kwargs)

        duration = str(datetime.utcnow() - start)
        logger.info(f"Callable {_callable.__name__} took {duration}")
        return result
    return wrapper
