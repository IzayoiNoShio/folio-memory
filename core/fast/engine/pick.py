"""Pure selection from *already authorized* candidates. Does not grant access."""
def choose(candidates, byte_limit):
    if type(byte_limit) is not int or byte_limit < 0:
        raise ValueError("invalid limit")
    items = tuple(candidates)
    if not items:
        return "unknown", None
    if len(items) > 1:
        return "conflict", None
    if len(items[0].value.encode("utf8")) > byte_limit:
        return "budget", None
    return "found", items[0]


if __name__ == "__main__":
    from types import SimpleNamespace
    candidates = [SimpleNamespace(value="旋律")]
    print(choose(candidates, 6)[0], choose(candidates, 5)[0],
          choose(candidates * 2, 100)[0], choose([], 20)[0])
