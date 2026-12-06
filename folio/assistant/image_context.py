"""Choose previous user attachments from one conversation, without loading blobs."""
import re
from heapq import nlargest

LIMIT = 4
_IMAGE = r"(?:그림|이미지|사진|도표|image|figure|fig\.?|photo|picture)"
_ORDINAL = {word: i for i, word in enumerate(
    ("첫", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열"), 1)}
_ORDINAL.update({"둘": 2, "셋": 3, "넷": 4})
_ORDINAL.update({word: i for i, word in enumerate(
    ("first", "second", "third", "fourth", "fifth", "sixth", "seventh",
     "eighth", "ninth", "tenth"), 1)})
_NUMBER = re.compile(
    rf"(?:#\s*|{_IMAGE}\s*(?:번호\s*)?)([0-9]{{1,8}})(?![0-9]|\.[a-z0-9])"
    rf"|(?<![0-9])([0-9]{{1,8}})\s*(?:번(?!째)|(?:번째|st|nd|rd|th)\s*{_IMAGE})"
    rf"|(?<!\w)({'|'.join(_ORDINAL)})\s*(?:번째|째)?\s*{_IMAGE}"
)


def all_images(rows):
    """Assign per-conversation numbers once per upload, never per recall."""
    result = []
    for row in rows:
        if row.get("role") != "user":
            continue
        for image in row.get("images", ()):
            result.append(dict(image, number=len(result)+1, file=row.get("file", ""),
                               message_id=row.get("id")))
    return result


def _mentions(text, name):
    """Match literal filenames, allowing Korean particles but not partial names."""
    if not name:
        return False
    i = text.find(name)
    while i >= 0:
        end = i + len(name)
        left = text[i-1] if i else " "
        right = text[end] if end < len(text) else " "
        if (not (left.isalnum() or left in "_./-")
                and not (right.isascii() and right.isalnum() or right in "_/-")
                and not (right == "." and text[end+1:end+2].isalnum())):
            return True
        i = text.find(name, i+1)
    return False


def propose(rows, text, current, excluded):
    """Reserve slots for new attachments, prioritize explicit then recent images.

    Recency includes previous recalls, including ones restored after restart.
    Only the same database ID denotes an identical attachment. A repeated
    filename (e.g. a revised plot) doesn't identify the same version.
    """
    slots = LIMIT - len(current)
    if slots <= 0:
        return []
    skip = set(excluded) | {im["id"] for im in current if "id" in im}
    images = [im for im in all_images(rows) if im["id"] not in skip]
    if len(images) <= slots:
        return images

    text = text.casefold().replace("\\", "/")
    numbers = {_ORDINAL[word] if word else int(prefix or suffix)
               for prefix, suffix, word in _NUMBER.findall(text)}
    last = {}
    for index, row in enumerate(rows):
        if row.get("role") == "user":
            last.update((im["id"], index) for im in row.get("images", ()))
            last.update((iid, index) for iid in row.get("recalled", ()))

    def rank(im):
        name = im["name"].casefold().replace("\\", "/")
        by_name = _mentions(text, name) or (
            "/" in name and _mentions(text, name.rsplit("/", 1)[-1]))
        return im["number"] in numbers, by_name, last[im["id"]], im["number"]

    return sorted(nlargest(slots, images, key=rank), key=lambda im: im["number"])
