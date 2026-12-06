"""Find a unique stretch of visible prose around a PDF click."""
import re
import unicodedata


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalnum())


def locate(sources, before, after):
    left, right = normalized(before), normalized(after)
    query, pivot = left + right, len(left)
    best, hits = 0, set()
    for path, source in sources.items():
        stripped = re.sub(r"(?<!\\)%[^\n]*|\\(?:label|cite\w*|ref)\{[^}]*\}|\\[a-zA-Z]+\*?",
                          lambda m: " "*len(m[0]), source)
        letters, offsets = [], []
        for i, c in enumerate(stripped):
            chars = normalized(c)
            letters.append(chars)
            offsets.extend([i]*len(chars))
        body = "".join(letters)
        # Seed on either side so a citation or column break can interrupt one side.
        for start in {max(0,pivot-6), max(0,pivot-3), pivot}:
            seed = query[start:start+6]
            if len(seed)<6:
                continue
            at = body.find(seed)
            while at >= 0:
                a,b = start,start+6
                shift = at-start
                while a>0 and a+shift>0 and query[a-1]==body[a+shift-1]:
                    a-=1
                while b<len(query) and b+shift<len(body) and query[b]==body[b+shift]:
                    b+=1
                if b-a>best:
                    best,hits=b-a,set()
                if b-a==best:
                    hits.add((path,offsets[shift+min(pivot,b-1)]))
                at=body.find(seed,at+1)
    return hits.pop() if len(hits)==1 else None
