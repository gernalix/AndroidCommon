"""Deterministic fake transport. No credentials, account, emulator or network."""
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from guide import root_under, validate_proof, download_proof, staging_manifest, synchronize
from anonymous import targets, fingerprint
from impact import audit
from spec import digest, Project, Refused, check_history, encode, public_url, read
from sync import GuideSync, exclusive, tree


class Nodes:
    def __init__(self):
        self.items={}
        self.writes=[]
        self.children={}
        self.counter=1
        self.fail=""
        self.anchor=self.create_node(None,"Private test boundary")
        self.unrelated=self.create_node(self.anchor,"Outside")
        self.writes.clear()

    def create_node(self,parent_id,name,position="bottom",note=""):
        if self.fail=="before":
            self.fail=""
            raise TimeoutError()
        identifier=str(UUID(int=self.counter))
        self.counter+=1
        self.items[identifier]={"name":name,"id":identifier,"note":note}
        self.children[identifier]=[]
        self.children.setdefault(parent_id,[]).append(identifier)
        self.writes.append(("create",identifier))
        if self.fail=="after":
            self.fail=""
            raise TimeoutError()
        return identifier

    def get_node(self,key):
        return dict(self.items[key])

    def list_nodes(self,key):
        return [self.get_node(n) for n in self.children[key]]

    def update_node(self,key,*,name,note):
        self.items[key].update(name=name,note=note)
        self.writes.append(("update",key))

    def move_node(self,key,destination,position):
        next(v for v in self.children.values() if key in v).remove(key)
        new=self.children[destination]
        new.insert(len(new) if position=="bottom" else position,key)
        self.writes.append(("move",key))


class Example(unittest.TestCase):
    def setUp(self):
        owner=tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        home=Path(owner.name)
        self.directory=home/"private"
        self.base=home/"fixture"
        self.guide=self.base/"guide"
        self.guide.mkdir(parents=True)
        self.api=Nodes()
        self.root,self.guard=root_under(self.api,self.api.anchor,"Fixture","An isolated example",self.directory,True)
        self.api.writes.clear()
        self.sha="a"*40
        self.config={"format":1,"root":{"title":"Fixture","note":"An isolated example"},
            "generated":"runtime/example.json",
            "sources":[{"root":"src","glob":"*.txt","marker":r'bind\("([a-z.]+)"\)'}],
            "structuralChecks":[{"source":"src/page.txt","pattern":r'^view (\w+)',"names":["Home","Read","Write"]}],
            "dependencies":[{"paths":["guide/*","runtime/*"],"internal":"Descriptive files are analysed separately."},
                            {"paths":["reader.py"],"contexts":["demo.read.page"]}]}
        (self.base/"src").mkdir()
        (self.base/"src/page.txt").write_text('view Home bind("start.page")\nview Read bind("read.page")\nview Write bind("write.page")\n')
        (self.base/"reader.py").write_text("value = 1\n")
        self.topics={k:{"key":"example."+k.lower(),"parent":p,"order":n,"related":[],"dependsOn":[],
                        "nodeId":None,"url":None,"state":"active"}
                     for k,p,n in [("X10",None,0),("X20","X10",1),("X30","X10",2)]}
        self.registry={"format":1,"appId":"org.example.demo","prefix":"demo","version":"1","supported":["1"],
            "channel":"preview","share":None,"topics":self.topics,
            "contexts":[{"uiId":number,"type":"screen","state":"active","key":"demo."+key+".page","since":"1",
                         "versions":["1"],"component":"src/page.txt#"+name,"topics":[chapter]}
                        for number,key,name,chapter in [(501,"start","Home","X10"),(720,"read","Read","X20"),(101,"write","Write","X30")]]}
        self.markdown="## X10 · Home\n\nWelcome to this example.\n\n## X20 · Read\n\nRead one page.\n\n## X30 · Write\n\nWrite a short note.\n"
        self.review={"version":"1","reviewer":"Fixture reviewer","scope":"First example",
                     "topics":{key:{"decision":"new","reason":"Matching explanation for this view."} for key in self.topics}}
        self.write()
        self.project=Project(self.base)
        self.project.generate(True)
        self.sync=GuideSync(self.api,self.project,self.root,self.directory,self.guard)

    def write(self):
        for key,row in [("project",self.config),("registry",self.registry),("impact",self.review)]:
            (self.guide/(key+".json")).write_text(encode(row))
        (self.guide/"chapters.md").write_text(self.markdown)

    def publish(self,**kwargs):
        return self.sync.run(sha=self.sha,write=True,**kwargs)

    def identifiers(self):
        return {k:n["id"] for k,n in tree(self.api,self.root).items()}

    def commit(self):
        def command(*args):
            return subprocess.check_output(["git","-C",str(self.base),*args],stderr=subprocess.DEVNULL).decode().strip()
        command("init","-q")
        command("add",".")
        command("-c","user.name=Fixture","-c","user.email=fixture@example.invalid","commit","-qm","fixture")
        return command("rev-parse","HEAD")

    def bind_published(self):
        self.publish()
        self.api.writes.clear()
        self.registry.update(share="https://workflowy.com/s/public/example",
                             rootFingerprint=fingerprint(self.root))
        for key,node in self.identifiers().items():
            self.topics[key].update(nodeId=node,url=self.registry["share"]+"#/"+node[-12:])
        self.write()
        self.sync.project=Project(self.base)
        self.publish()
        self.api.writes.clear()

    def stage_chapter(self):
        self.bind_published()
        self.topics["X40"]=dict(self.topics["X30"],key="example.another",order=3,
                                nodeId=None,url=None,staged=True)
        self.registry["contexts"][1]["topics"].append("X40")
        self.markdown=self.markdown.replace("Read one page.","Read a second page.")
        self.markdown+="\n## X40 · Next edition\n\nAn upcoming feature.\n"
        self.topics["X30"].update(parent=None,order=2)
        self.write()
        self.sync.project=Project(self.base)

    def test_runtime_carries_only_the_approved_public_share(self):
        self.assertIsNone(self.project.runtime()["share"])
        self.bind_published()
        generated=self.sync.project.runtime()
        self.assertEqual(self.registry["share"],generated["share"])
        self.assertEqual(generated["topics"]["X20"]["url"],self.topics["X20"]["url"])
        self.assertNotIn(self.api.anchor,encode(generated))
        self.topics["X20"]["url"]=self.registry["share"]+"/%2e%2e/other"
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)

    def test_append_preparation_then_publish_and_preserve_every_previous_identity(self):
        self.stage_chapter()
        before=tree(self.api,self.root)
        prior=self.sync.last.read_bytes()
        with self.assertRaises(Refused):
            self.publish()
        report=self.sync.run(sha=self.sha,prepare=True)
        self.assertEqual([(o["action"],o["topic"]) for o in report["operations"]],[("create","X40")])
        self.assertFalse(self.api.writes)
        self.publish(prepare=True,expected_plan=digest(report))
        self.assertEqual(self.publish(prepare=True)["operations"],[])
        self.assertEqual(prior,self.sync.last.read_bytes())
        after=tree(self.api,self.root)
        self.assertEqual({k:after[k] for k in before},before)
        new=after["X40"]
        self.assertEqual(self.api.writes,[("create",new["id"])])
        self.assertNotIn("upcoming",new["note"])
        self.assertNotIn("Next edition",new["name"])
        self.assertIn("Not released",new["note"])
        manifest=staging_manifest(self.sync.project,read(self.directory/"last-prepared.json"))
        self.assertNotIn("X40",targets(self.sync.project,None)[1])
        self.assertEqual(targets(self.sync.project,manifest)[1]["X40"],fingerprint(new["id"]))
        bad=copy.deepcopy(manifest)
        bad["fingerprints"]["X10"]="b"*64
        with self.assertRaises(Refused):
            targets(self.sync.project,bad)
        self.topics["X40"].update(nodeId=new["id"],url=self.registry["share"]+"#/"+new["id"][-12:],
                                 previousTitles=[new["name"]],staged=False)
        self.registry["channel"]="release"
        self.write()
        self.sync.project=Project(self.base)
        approved=targets(self.sync.project,None)[3]
        self.assertEqual(approved["Next edition"],approved[new["name"]])
        self.publish()
        self.assertEqual(self.identifiers(),{k:v["id"] for k,v in after.items()})
        self.assertEqual(self.api.items[new["id"]]["name"],"Next edition")
        self.assertEqual(self.publish()["operations"],[])

    def test_reservation_recovery_and_release_prohibition(self):
        self.stage_chapter()
        self.api.fail="after"
        with self.assertRaises(TimeoutError):
            self.publish(prepare=True)
        self.publish(prepare=True)
        self.assertEqual(len(self.api.writes),1)
        self.registry["channel"]="release"
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)
        self.registry["channel"]="preview"
        self.topics["X40"].pop("staged")
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)

    def test_preflight_title_aliases_and_old_public_addresses_are_stable(self):
        self.bind_published()
        self.topics["X10"]["aliases"]=[self.registry["share"]+"#/111111111111"]
        before=copy.deepcopy(self.registry)
        self.topics["X10"]["aliases"]=[]
        with self.assertRaises(Refused):
            check_history(before,self.registry)
        self.topics["X10"]["previousTitles"]=["Read"]
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)
        self.topics["X10"].update(previousTitles=["Welcome"],nodeId=str(UUID(int=999)))
        with self.assertRaises(Refused):
            check_history(before,self.registry,branch=True)

    def test_preview_cannot_overwrite_a_release(self):
        from types import SimpleNamespace
        self.bind_published()
        self.sha=self.commit()
        (self.directory/"last-verified-publication.json").write_text(encode({"channel":"release"}))
        with self.assertRaisesRegex(Refused,"Preview cannot replace"):
            synchronize(SimpleNamespace(command="preview",bootstrap=False),self.sync.project,self.directory)

    def test_create_dry_run_and_repeated_noop(self):
        self.assertEqual(len(self.sync.run()["operations"]),3)
        self.assertFalse(self.api.writes)
        self.publish()
        self.assertEqual(len(self.api.writes),3)
        self.api.writes.clear()
        self.assertEqual(self.publish()["operations"],[])
        self.assertEqual(self.publish()["operations"],[])
        self.assertFalse(self.api.writes)
        self.assertEqual(self.api.children[self.api.anchor],[self.api.unrelated,self.root])
        self.assertTrue(list(self.directory.glob("before-*.json")))

    def test_lost_create_acknowledgement_is_adopted_once(self):
        self.api.fail="after"
        with self.assertRaises(TimeoutError):
            self.publish()
        self.assertTrue(read(self.sync.state)["pending"])
        self.publish()
        self.assertEqual(len(self.api.writes),3)
        self.assertEqual(self.publish()["operations"],[])

    def test_unknown_create_not_replayed_blindly(self):
        self.api.fail="before"
        with self.assertRaises(TimeoutError):
            self.publish()
        self.assertEqual(len(self.sync.run()["operations"]),3)
        with self.assertRaises(Refused):
            self.publish()
        self.publish(recover=True)
        self.assertEqual(len(self.api.writes),3)

    def test_edit_move_reorder_and_deprecate_retain_ids(self):
        self.publish()
        old=self.identifiers()
        self.project.topics["X30"]["order"]=0
        self.project.content["X30"]["title"]="Compose"
        self.assertEqual({e["action"] for e in self.publish()["operations"]},{"order","update"})
        self.project.topics["X30"].update(parent=None,order=2,state="deprecated")
        self.assertEqual({e["action"] for e in self.publish()["operations"]},{"move","update"})
        self.project.topics["X30"]["state"]="archived"
        self.publish()
        self.assertEqual(self.identifiers(),old)
        self.assertIn("Archived",self.api.items[old["X30"]]["note"])
        del self.project.topics["X30"]
        with self.assertRaises(Refused):
            self.publish()

    def test_detect_human_conflict_without_overwriting(self):
        self.publish()
        self.api.writes.clear()
        node=self.api.items[self.identifiers()["X20"]]
        node["note"]="External contribution\n"+node["note"]
        with self.assertRaises(Refused):
            self.publish()
        self.assertEqual(self.api.writes,[])
        self.assertIn("External contribution",node["note"])

    def test_foreign_node_or_unexpected_reorder(self):
        self.publish()
        items=self.api.children[self.identifiers()["X10"]]
        items.reverse()
        with self.assertRaises(Refused):
            self.publish()
        items.reverse()
        self.api.create_node(self.root,"Comment")
        with self.assertRaises(Refused):
            self.publish()

    def test_writer_and_root_boundary(self):
        with exclusive(self.directory):
            with self.assertRaises(Refused):
                self.publish()
        self.api.move_node(self.root,self.api.unrelated,0)
        with self.assertRaises(Refused):
            self.publish()
        self.assertEqual(self.api.children[self.root],[])

    def test_link_change_changes_only_cross_references(self):
        self.publish()
        self.project.topics["X10"]["related"]=["X20"]
        self.project.topics["X20"]["url"]="https://workflowy.com/s/public/example#/000000001111"
        self.assertEqual([x["topic"] for x in self.publish()["operations"]],["X10"])
        self.assertEqual(self.publish()["operations"],[])
        self.assertFalse(public_url("https://workflowy.com/#/000000001111"))
        self.assertFalse(public_url("https://workflowy.com.example/s/test"))
        self.assertFalse(public_url("https://workflowy.com/s/test?access=bad"))

    def test_registry_tombstones_and_concurrent_collision(self):
        before=copy.deepcopy(self.registry)
        self.registry["contexts"].pop()
        with self.assertRaises(Refused):
            check_history(before,self.registry)
        self.registry["contexts"].append(dict(before["contexts"][-1],key="demo.replacement"))
        with self.assertRaises(Refused):
            check_history(before,self.registry,branch=True)
        self.registry["contexts"][-1]["uiId"]=501
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)

    def test_guard_new_surface_relation_and_generated_artifact(self):
        self.assertEqual(self.project.inventory(),3)
        (self.base/"runtime/example.json").write_text("stale")
        with self.assertRaises(Refused):
            self.project.generate()
        with (self.base/"src/page.txt").open("a") as source:
            source.write("view Missing\n")
        with self.assertRaises(Refused):
            self.project.inventory()
        self.topics["X10"]["related"]=["X00"]
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)

    def test_end_to_end_git_behavior_change_only_one_chapter(self):
        base=self.commit()
        self.publish()
        ids=self.identifiers()
        self.api.writes.clear()
        (self.base/"reader.py").write_text("value = 2\n")
        self.markdown=self.markdown.replace("Read one page.","Read two pages.")
        self.review["scope"]="Raise the reading limit"
        self.review["topics"]={"X20":{"decision":"updated","reason":"Explain the two-page allowance."}}
        self.write()
        revised=Project(self.base)
        revised.generate(True)
        self.sha=self.commit()
        self.assertEqual(revised.inventory(),3)
        report=audit(revised,base)
        self.assertEqual(report["topics"],["X20"])
        self.assertEqual(report["files"]["reader.py"]["uiIds"],[720])
        self.sync.project=revised
        self.publish()
        self.publish()
        self.assertEqual(self.api.writes,[("update",ids["X20"])])
        self.assertEqual(ids,self.identifiers())
        (self.base/"reader.py").write_text("value = 3\n")
        self.commit()
        with self.assertRaises(Refused):
            audit(revised,self.sha)

    def test_verified_public_report_requires_fresh_readback_version_revision_and_every_chapter(self):
        self.bind_published()
        self.project=self.sync.project
        registry=digest(self.project.registry)
        request={"registry":registry,"revision":self.sha,"afterMs":1234567890123}
        success=dict(revision=self.sha,registry=registry,version="1",startedAtMs=1234567890124,
                     atMs=1234567890140,run=77,success=True,contentMatches=True,verified=3,
                     topics={key:{"nodeId":t["nodeId"],"url":t["url"]} for key,t in self.topics.items()},
                     share=self.registry["share"],rootFingerprint=self.registry["rootFingerprint"])
        validate_proof(self.project,success,request,77)
        for key,value in dict(version="2",verified=2,startedAtMs=1234567890122,atMs=1234567890122,
                              success=False,contentMatches=False,revision="b"*40,registry="wrong",run=76,
                              rootFingerprint="c"*64,topics={},share=None,pending=["X30"]).items():
            with self.subTest(key=key),self.assertRaises(Refused):
                validate_proof(self.project,dict(success,**{key:value}),request,77)

    def test_public_evidence_download_bound_to_attempt_and_artifact_digest(self):
        import hashlib
        import io
        import zipfile
        from unittest.mock import patch
        self.project.config["repository"]="example/client"
        proof=dict(revision=self.sha,run=77,attempt=2)
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w") as archive:
            archive.writestr("anonymous.json",encode(proof))
        raw=data.getvalue()
        artifact={"name":"guide-evidence-2-"+self.sha,"id":888,"expired":False,
                  "size_in_bytes":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
        def response(args,**kwargs):
            path=args[-1]
            if path.endswith("/runs/77"):
                out=encode(dict(head_sha=self.sha,run_attempt=2,conclusion="success")).encode()
            elif path.endswith("/artifacts?per_page=100"):
                out=encode(dict(artifacts=[artifact])).encode()
            else:
                self.assertTrue(path.endswith("/artifacts/888/zip"))
                out=raw
            return subprocess.CompletedProcess(args,0,stdout=out)
        with patch("guide.subprocess.run",side_effect=response):
            self.assertEqual(download_proof(self.project,self.sha,77),proof)
            artifact["digest"]="sha256:"+"0"*64
            with self.assertRaises(Refused):
                download_proof(self.project,self.sha,77)
            artifact["name"]="guide-evidence-1-"+self.sha
            with self.assertRaises(Refused):
                download_proof(self.project,self.sha,77)

    def test_write_rechecks_reviewed_plan(self):
        proposal=self.sync.run(sha=self.sha)
        self.project.content["X10"]["body"]="Changed between proposal and write."
        with self.assertRaises(Refused):
            self.publish(expected_plan=digest(proposal))
        self.assertEqual(self.api.writes,[])
        current=self.sync.run(sha=self.sha)
        self.assertEqual(len(self.publish(expected_plan=digest(current))["operations"]),3)

    def test_first_reservation_survives_a_rejected_preview_and_followup(self):
        first=self.commit()
        self.topics["X20"]["key"]="example.other"
        self.review["scope"]="A draft attempts to appropriate a chapter"
        self.write()
        bad=self.commit()
        with self.assertRaises(Refused):
            audit(Project(self.base),first)
        (self.base/"reader.py").write_text("value = 3\n")
        self.review["scope"]="Changing the baseline cannot validate a collision"
        self.write()
        followup=self.commit()
        with self.assertRaises(Refused):
            audit(Project(self.base),bad)
        self.topics["X20"]["key"]="example.x20"
        self.review["scope"]="Restore the original registered owner"
        self.write()
        self.commit()
        report=audit(Project(self.base),followup)
        self.assertIn("X20",report["topics"])
        self.assertEqual(report["rejectedPreviewBindings"],[
            {"commit":bad,"id":"X20","reservedKey":"example.x20"}])

    def test_history_retains_published_bindings_even_after_a_later_unrelated_change(self):
        self.commit()
        self.registry["share"]="https://workflowy.com/s/public/example"
        self.registry["rootFingerprint"]="a"*64
        for n,row in enumerate(self.topics.values(),1):
            node=str(UUID(int=n))
            row.update(nodeId=node,url=self.registry["share"]+"#/"+node[-12:])
        self.write()
        self.commit()
        self.topics["X20"]["key"]="example.other"
        self.write()
        corrupted=self.commit()
        self.topics["X20"]["key"]="example.x20"
        self.review["scope"]="Returning a label cannot repair a published conflict"
        self.write()
        self.commit()
        with self.assertRaises(Refused):
            audit(Project(self.base),corrupted)

    def test_release_gate_and_revision_identity(self):
        self.registry["channel"]="release"
        self.write()
        with self.assertRaises(Refused):
            Project(self.base)
        with self.assertRaises(Refused):
            self.sync.run(write=True,sha="short")
        self.assertEqual(self.api.writes,[])


if __name__=="__main__":
    unittest.main()
