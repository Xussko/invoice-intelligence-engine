"""Install the pinned English model for the Windows wheel."""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

url = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata"
target = Path(".tessdata/eng.traineddata")
target.parent.mkdir(exist_ok=True)
data = target.read_bytes() if target.exists() else urlopen(url, timeout=60).read()
if sha256(data).hexdigest() != "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2":
    raise ValueError("Unexpected English language data")
target.write_bytes(data)
