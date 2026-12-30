package com.gernalix.common.settings

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PublicGuideTest {
    private val share="https://workflowy.com/s/public/example"
    private val chapter="#/000000000001"

    @Test fun allowOnlyBoundPublicChapterDestinations() {
        assertTrue(HelpGuide.inShare(share,share+chapter))
        assertTrue(HelpGuide.inShare(share,"$share/subchapter"))
        for(address in listOf(share,"$share-extra$chapter","https://workflowy.com/s/other/example$chapter",
            "https://example.invalid/s/public/example$chapter","http://workflowy.com/s/public/example$chapter",
            "$share?ref=outside$chapter","$share#/invalid","$share#","$share/../other")) {
            assertFalse(HelpGuide.inShare(share,address))
        }
        assertFalse(HelpGuide.inShare(null,share+chapter))
        assertFalse(HelpGuide.inShare(share+chapter,share+chapter))
    }

    @Test fun rejectEscapedPathSeparatorsAndAmbiguousLinks() {
        for(segment in listOf("%2e%2e","%2F","%5c","%252e%252e","%25","..",".")) {
            assertFalse(HelpGuide.publicAddress("$share/$segment/unrelated"))
        }
        assertFalse(HelpGuide.publicAddress("https://workflowy.com@example.invalid/s/a/b"))
        assertFalse(HelpGuide.publicAddress("https://workflowy.com:8443/s/a/b"))
    }
}
