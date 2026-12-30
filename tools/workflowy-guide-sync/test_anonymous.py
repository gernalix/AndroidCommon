"""Synthetic public-outline fixtures. The online check runs separately against the dedicated public guide."""
import unittest
from uuid import UUID

from anonymous import bind_public_root, exact_content, fingerprint, same_share, validate
from spec import Refused


class Anonymous(unittest.TestCase):
    def setUp(self):
        node=str(UUID(int=100))
        self.known={"Chapter":fingerprint(node)}
        self.item={"id":node,"label":"Chapter","selected":True,"writable":False,
                   "note":"Safe text.\n\nRead more.\nGuide topic X10","refs":[],"visible":True}
        self.root="https://workflowy.com/s/public/example"

    def test_match_exact_chapter_and_disable_writes(self):
        self.assertEqual(validate([self.item],self.known,"Chapter"),self.item)
        for override in [{"id":str(UUID(int=200))},{"selected":False},{"writable":True},{"visible":False},
                         {"label":"Unexpected"},{"id":""}]:
            with self.subTest(field=next(iter(override))),self.assertRaises(Refused):
                validate([dict(self.item,**override)],self.known,"Chapter")
        with self.assertRaises(Refused):
            validate([self.item,dict(self.item,label="Another",selected=False,visible=False)],self.known,"Chapter")

    def test_public_root_requires_the_original_children_and_a_second_exact_binding(self):
        public={"title":"Walkthrough","note":"Choose an item."}
        known=dict(self.known,Walkthrough=fingerprint(str(UUID(int=203))))
        top=dict(self.item,label=public["title"],id=str(UUID(int=208)),note=public["note"])
        child=dict(self.item,selected=False)
        def resolve(rows):
            return bind_public_root(rows,known,public,["Chapter"])
        self.assertEqual(resolve([top,child]),fingerprint(top["id"]))
        with self.assertRaises(Refused):
            validate([top,child],known,public["title"])
        known["Walkthrough"]=resolve([top,child])
        self.assertEqual(validate([top,child],known,"Walkthrough"),top)
        for override in [{"writable":True},{"note":"Other text"},{"label":"Other"},
                         {"id":child["id"]},{"refs":[self.root+"/other"]}]:
            with self.assertRaises(Refused):
                resolve([dict(top,**override),child])
        for rows in [[top],[top,child,child],[top,dict(child,id=str(UUID(int=88)))],
                     [top,child,dict(child,label="Unknown")],[top,dict(child,writable=True)]]:
            with self.assertRaises(Refused):
                resolve(rows)

    def test_accept_only_approved_previous_title_on_the_same_node(self):
        titles=dict(self.known,Renamed=self.known["Chapter"])
        self.assertEqual(validate([self.item],titles,"Renamed"),self.item)
        with self.assertRaises(Refused):
            validate([dict(self.item,id=str(UUID(int=999)))],titles,"Renamed")
        with self.assertRaises(Refused):
            validate([self.item],titles,"Unknown")

    def test_allow_only_verified_share(self):
        self.assertTrue(same_share(self.root,self.root+"#/000000000001"))
        self.assertFalse(same_share(self.root,"https://workflowy.com/#/000000000001"))
        self.assertFalse(same_share(self.root,self.root+"-other#/000000000001"))
        self.assertFalse(same_share(self.root,self.root+"/../../outside"))
        self.assertFalse(same_share(self.root,self.root+"?token=invalid"))

    def test_compare_text_and_every_link(self):
        address=self.root+"#/000000000001"
        planned={"note":'Safe text.\n\n<a href="'+address+'">Read more.</a>\nGuide topic X10'}
        actual=dict(self.item,refs=[address])
        self.assertTrue(exact_content(actual,planned,[address]))
        self.assertFalse(exact_content(actual,planned,[]))
        self.assertFalse(exact_content(dict(actual,note="Different"),planned,[address]))
        self.assertFalse(exact_content(dict(actual,refs=[address,address]),planned,[address]))
