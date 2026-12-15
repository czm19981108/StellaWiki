"""Check cached comparison content without sending any generation requests."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen


def read(url):
    with urlopen(url, timeout=30) as response:
        return response.read()


def verify(folder, samples):
    count = 0
    names = samples.read_text(encoding="utf-8-sig").splitlines()
    if not names:
        raise ValueError("Empty samples file")
    for i, name in enumerate(names, 90001):
        source = folder / f"deepwiki_cache_local_local_{name}_zh.json"
        cache = json.loads(source.read_text(encoding="utf8"))
        expected = {k: v["content"] for k, v in cache["generated_pages"].items()}
        query = f"owner=local&repo={name}&repo_type=local&language=zh"
        deep = json.loads(read(f"http://127.0.0.1:3001/api/wiki_cache?{query}"))
        stella = json.loads(read(f"http://127.0.0.1:3200/backend/v1/repositories/{i}?kind=wiki-page"))
        docs = stella["documents"]
        if (not expected or not all(expected.values()) or len(docs) != len(expected)
                or {k: v["content"] for k, v in deep["generated_pages"].items()} != expected
                or {v["stable_key"].split(":", 2)[2]: v["content"] for v in docs} != expected):
            raise ValueError(f"{name} cache comparison failed")
        read(f"http://127.0.0.1:3001/local/{name}?type=local&language=zh")
        read(f"http://127.0.0.1:3200/repositories/{i}")
        print(name, len(expected), "pages OK")
        count += len(expected)
    print(count, "pages verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("backup", type=Path)
    parser.add_argument("samples", type=Path)
    args = parser.parse_args()
    verify(args.backup, args.samples)
