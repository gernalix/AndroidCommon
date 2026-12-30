"""Version 1 guide contract. Works without Android, network access or credentials."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

STATES = {"active", "deprecated", "archived"}
KINDS = {"screen","menu","submenu","dialog","prompt","sheet","wizard","recovery","error",
         "message","permission","picker","panel","action","empty","form"}
TOPIC = re.compile(r"[A-Z][A-Z0-9-]{2,31}")
SEMANTIC = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+")
TITLE = re.compile(r"^## ([A-Z][A-Z0-9-]{2,31}) · (.+)$", re.M)


class Refused(ValueError):
    """Fixed diagnostics, never raw personal or remote content."""


def require(test, reason):
    if not test:
        raise Refused(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def unique_object(items):
    result = dict(items)
    require(len(items) == len(result), "Duplicate JSON property")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def safe_path(root, name):
    candidate = (root / name).resolve()
    require(candidate.is_relative_to(root.resolve()) and not Path(name).is_absolute(), "File outside project")
    return candidate


def public_url(url):
    if not isinstance(url, str):
        return False
    if any(ord(x)<33 for x in url) or re.search(r"%(?:2e|2f|5c|25)",url,re.I):
        return False
    parsed = urlsplit(url)
    return bool(parsed.scheme == "https" and parsed.netloc == "workflowy.com" and not parsed.query
                and re.fullmatch(r"/s/[A-Za-z0-9._~%/-]+", parsed.path)
                and not {".",".."}.intersection(parsed.path.split("/"))
                and (not parsed.fragment or re.fullmatch(r"/[a-f0-9-]{12,36}", parsed.fragment)))


def uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def chapters(markdown):
    require(not re.search(r"https?://|op://|BEGIN [A-Z ]*PRIVATE KEY|<[/!]?[a-zA-Z]", markdown),
            "Use typed relations for links. Only plain, public text is allowed")
    headers = list(TITLE.finditer(markdown))
    require(headers and not markdown[:headers[0].start()].strip(), "Unrecognised chapter heading")
    result = {}
    for i, match in enumerate(headers):
        key, title = match.groups()
        end = headers[i+1].start() if i+1 < len(headers) else len(markdown)
        body = markdown[match.end():end].strip()
        require(key not in result and 10 <= len(body) <= 12000 and not re.search(r"^## ", body, re.M),
                "Missing, oversized or duplicate chapter")
        require(0 < len(title.strip()) <= 160 and title == title.strip(), "Invalid chapter title")
        result[key] = {"title":title, "body":body}
    return result


def check_history(previous, current, *, branch=False):
    """Retired identities remain reserved. Concurrent branches may each introduce distinct IDs."""
    require(previous["appId"] == current["appId"], "Registry owner changed")
    if previous.get("share") and (not branch or current.get("share")):
        require(previous["share"]==current.get("share") and
                previous.get("rootFingerprint")==current.get("rootFingerprint"), "Replaced public guide")
    by_key = {e["key"]:e for e in current["contexts"]}
    by_id = {e["uiId"]:e for e in current["contexts"]}
    for old in previous["contexts"]:
        item = by_key.get(old["key"])
        other = by_id.get(old["uiId"])
        if branch and not item and not other:
            continue
        require(item and item == other and item["since"] == old["since"], "Removed, reused or re-numbered UI identity")
        if not branch:
            require(old["state"] == "active" or item["state"] != "active", "Retired UI identifier cannot be recycled")
    for key, old in previous["topics"].items():
        if branch and key not in current["topics"]:
            require(old["key"] not in {x["key"] for x in current["topics"].values()}, "Concurrent topic renumbered")
            continue
        require(key in current["topics"], "Chapter removed. Retain an archived entry")
        new = current["topics"][key]
        require(old["key"] == new["key"], "Topic ID reused")
        if not branch:
            require(old["state"]=="active" or new["state"]!="active","Retired chapter ID cannot be recycled")
        if old.get("nodeId") and (not branch or new.get("nodeId")):
            require(old["nodeId"] == new.get("nodeId"), "Replaced remote identity")
            if not branch:
                require({old["url"],*old.get("aliases",[])} <= {new.get("url"),*new.get("aliases",[])},
                        "A supported public link was removed")


class Project:
    def __init__(self, base):
        self.base = Path(base).resolve()
        self.config = read(self.base / "guide/project.json")
        self.registry = read(self.base / "guide/registry.json")
        self.content = chapters((self.base / "guide/chapters.md").read_text())
        self.topics = self.registry["topics"]
        self.contexts = self.registry["contexts"]
        self.validate()

    def validate(self):
        r = self.registry
        require(r["format"] == 1 and self.config["format"] == 1 and SEMANTIC.fullmatch(r["appId"]), "Invalid registry")
        require(re.fullmatch(r"[a-z][a-z0-9_-]*", r["prefix"]), "Invalid key namespace")
        require(r["channel"] in {"preview","release"} and r["version"] in r["supported"] and
                all(re.fullmatch(r"[0-9][a-zA-Z0-9_.-]*", v) for v in r["supported"]), "Inconsistent versions")
        require(set(self.content) == set(self.topics) and self.topics and self.contexts, "Content and registry differ")
        require(not r.get("share") or (public_url(r["share"]) and "#" not in r["share"] and
                re.fullmatch(r"[a-f0-9]{64}",r.get("rootFingerprint",""))),"Private or invalid root URL")
        require(not re.search(r"https?://|op://|<",self.config["root"]["title"]+self.config["root"]["note"]),
                "Root must contain only public text")
        keys, nodes, urls, ranks = set(), set(), set(), set()
        labels = {self.config["root"]["title"]}
        for key, topic in self.topics.items():
            require(TOPIC.fullmatch(key) and topic["state"] in STATES and topic["key"] not in keys and
                    SEMANTIC.fullmatch(topic["key"]), "Invalid topic identity")
            keys.add(topic["key"])
            previous=topic.get("previousTitles",[])
            require(isinstance(previous,list) and (not previous or topic.get("nodeId")), "Unbound previous title")
            for title in [self.content[key]["title"],*previous]:
                require(isinstance(title,str) and 0<len(title)<=160 and title==" ".join(title.split())
                        and title not in labels and not re.search(r"https?://|op://|<|\u200b",title),
                        "Ambiguous or invalid public title")
                labels.add(title)
            parent = topic["parent"]
            require((parent is None or parent in self.topics) and type(topic["order"]) is int and
                    (parent, topic["order"]) not in ranks, "Missing parent or conflicting sibling order")
            ranks.add((parent,topic["order"]))
            for prop in ("related","dependsOn"):
                refs = topic.get(prop, [])
                require(isinstance(refs,list) and len(set(refs)) == len(refs) and key not in refs and
                        set(refs) <= self.topics.keys(), "Broken chapter dependency")
            seen = set()
            p = key
            while p is not None:
                require(p not in seen and len(seen) < 24, "Cyclic or excessive nesting")
                seen.add(p)
                p = self.topics[p]["parent"]
            node, link = topic.get("nodeId"), topic.get("url")
            require(bool(node) == bool(link), "Public locator requires both identity and URL")
            staged=topic.get("staged",False)
            require(type(staged) is bool and (not staged or
                    (r.get("share") and r["channel"]=="preview" and topic["state"]=="active"
                     and node is None and link is None)), "Invalid preview reservation")
            require(node or not topic.get("aliases"),"Unbound public aliases")
            if node:
                require(uuid(node) and node not in nodes, "Duplicate or invalid public node")
                nodes.add(node)
                for url in [link]+topic.get("aliases",[]):
                    require(public_url(url) and r.get("share") and (url.startswith(r["share"].rstrip("/")+"/") or
                            url.startswith(r["share"]+"#/")) and url not in urls,
                            "Duplicate, internal or foreign link")
                    urls.add(url)
            elif r["channel"]=="release" or (r.get("share") and not staged):
                raise Refused("Unverified chapter blocks release")
        require(not r.get("share") or nodes,"A public guide must retain its existing bindings")
        identifiers, semantic, referenced = set(),set(),set()
        for item in self.contexts:
            key, number = item["key"], item["uiId"]
            require(type(number) is int and 0 < number < 2**53 and number not in identifiers, "Missing or duplicate numeric UI ID")
            require(SEMANTIC.fullmatch(key) and key.startswith(r["prefix"] + ".") and key not in semantic,
                    "Duplicate or foreign semantic key")
            require(item["type"] in KINDS and item["state"] in STATES and item["since"], "Invalid UI lifecycle")
            require(isinstance(item["component"],str) and "#" in item["component"], "No source binding")
            identifiers.add(number)
            semantic.add(key)
            refs = item["topics"]
            require(refs and len(refs)==len(set(refs)) and set(refs)<=self.topics.keys(), "Unmapped UI or unknown topic")
            if item["state"] == "active":
                require(r["version"] in item["versions"] and self.topics[refs[0]]["state"]=="active",
                        "Active UI has no supported chapter")
                referenced.update(refs)
        require(not {k for k,t in self.topics.items() if t["state"]=="active" and k not in referenced},
                "Orphan active chapter")

    def staged(self):
        return {key for key,topic in self.topics.items() if topic.get("staged")}

    def ordered(self, parent=None):
        children = sorted((t["order"], k) for k,t in self.topics.items() if t["parent"] == parent)
        for _, key in children:
            yield key
            yield from self.ordered(key)

    def runtime(self):
        namespace = self.registry["prefix"]+"."
        return {"format":1, "version":self.registry["version"], "appId":self.registry["appId"],
                "share":self.registry.get("share"),
                "contexts":{e["key"].removeprefix(namespace):{"id":e["uiId"], "topics":e["topics"]}
                            for e in self.contexts if e["state"]=="active"},
                "topics":{key:dict(self.content[key], url=topic.get("url"), related=topic["related"])
                          for key,topic in self.topics.items()}}

    def generate(self, write=False):
        target = safe_path(self.base,self.config["generated"])
        data = (encode(self.runtime())+"\n").encode()
        if write:
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes(data)
        require(target.read_bytes()==data, "Generated registry is stale")

    def inventory(self):
        config = self.config
        sources = {}
        for rule in config["sources"]:
            root = safe_path(self.base,rule["root"])
            require(root.is_dir(), "Missing UI root")
            markers = re.compile(rule["marker"])
            for path in root.rglob(rule["glob"]):
                text = path.read_text()
                name = str(path.relative_to(self.base))
                if rule.get("interactive") and re.search(rule["interactive"],text):
                    require(name in {i["source"] for i in config.get("structuralChecks",[])},
                            "New UI file needs an inventory: "+name)
                for key in markers.findall(text):
                    name_key=self.registry["prefix"]+"."+key
                    require(name_key not in sources, "Duplicate typed declaration: "+name_key)
                    sources[name_key]=name
                for rule_type in config.get("surfaceChecks",[]):
                    for match in re.finditer(rule_type["find"],text,re.M):
                        section=text[match.start():match.start()+rule_type["span"]]
                        require(re.search(rule_type["requires"],section,re.S), "Missing surface binding in "+name)
        wanted = {e["key"]:e for e in self.contexts if e["state"]=="active"}
        require(set(wanted)==set(sources), "Inventory mismatch: "+str(sorted(set(wanted)^set(sources))))
        for key,item in wanted.items():
            file, symbol = item["component"].split("#",1)
            require(sources[key] == file and symbol and re.search(r"\b"+re.escape(symbol)+r"\b",safe_path(self.base,file).read_text()),
                    "Mismatched component for "+key)
        for dependency in config.get("dependencies",[]):
            require(set(dependency.get("topics",[])) <= self.topics.keys() and set(dependency.get("contexts",[])) <= wanted.keys(),
                    "Invalid dependency rule")
        for group in config.get("structuralChecks", []):
            text=safe_path(self.base,group["source"]).read_text()
            actual=set(re.findall(group["pattern"],text,re.M))
            require(actual==set(group["names"]), "Missing, renamed or new unreviewed surface in "+group["source"])
        for version in config.get("versionChecks", []):
            value=re.findall(version["pattern"],safe_path(self.base,version["source"]).read_text(),re.M)
            require(value==[self.registry[version["field"]]],"Product and guide metadata disagree")
        return len(wanted)
