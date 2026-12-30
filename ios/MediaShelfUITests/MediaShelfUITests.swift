// MediaShelfUITests.swift
// End-to-end flows against the in-process mock backend. Every test launches
// the app with `--mock-server`, so nothing here touches rj-server and the
// shelf starts from the same fixtures every time.
//
// Element lookups use the accessibility identifiers set in the views
// (login.*, home.*, shelf.*, detail.*, search.*, preview.*). On iPhone Duo
// the tab bar can sit on the side and secondary toolbar items fold into a
// "More" menu, so the helpers below look in more than one place.

import XCTest

final class MediaShelfUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    // MARK: Launch helpers

    @MainActor
    private func launch(signedIn: Bool = true, extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["--mock-server"] + (signedIn ? ["--mock-signed-in"] : []) + extra
        app.launch()
        return app
    }

    /// Switch tabs and wait until something that only lives on that tab shows up.
    @MainActor
    private func openTab(_ name: String, in app: XCUIApplication, expecting marker: XCUIElement) {
        let byName = NSPredicate(format: "label == %@ OR identifier == %@", name, name)
        let candidates = [app.tabBars.buttons.matching(byName), app.buttons.matching(byName)]
        for _ in 0..<3 {
            for candidate in candidates where candidate.count > 0 {
                let hittable = candidate.allElementsBoundByIndex.first { $0.isHittable } ?? candidate.firstMatch
                hittable.tap()
                if marker.waitForExistence(timeout: 4) { return }
            }
        }
        XCTFail("Couldn't reach the \(name) tab.\n\(app.debugDescription)")
    }

    /// Drag a sideways row until this element is well inside the screen, then
    /// tap it. Drags go toward the element and stop without a fling, since
    /// `swipeLeft` can throw the row right past it.
    /// `isHittable` throws for offscreen elements, so compare frames instead.
    @MainActor
    private func tapScrollingIntoView(_ element: XCUIElement, in app: XCUIApplication) {
        let screen = app.windows.firstMatch.frame
        // Clear of the edges, and of the rail on iPhone Duo's trailing side.
        let reach = (screen.minX + screen.width * 0.1)...(screen.minX + screen.width * 0.7)
        let origin = app.windows.firstMatch.coordinate(withNormalizedOffset: .zero)
        var tries = 0
        while !reach.contains(element.frame.midX), tries < 6 {
            let y = element.frame.midY - screen.minY
            let goLeft = element.frame.midX > reach.upperBound
            let from = screen.width * (goLeft ? 0.7 : 0.2), to = screen.width * (goLeft ? 0.2 : 0.7)
            origin.withOffset(CGVector(dx: from, dy: y))
                .press(forDuration: 0.05, thenDragTo: origin.withOffset(CGVector(dx: to, dy: y)),
                       withVelocity: .default, thenHoldForDuration: 0.3)
            tries += 1
        }
        XCTAssertTrue(screen.contains(element.frame), "\(element) never scrolled on screen")
        element.tap()
    }

    /// Drag the page up until this element can be tapped. `app.swipeUp()` doesn't
    /// move the page on iPhone Duo's open display, so drag in the window instead.
    @MainActor
    private func scrollUp(to element: XCUIElement, in app: XCUIApplication) {
        let window = app.windows.firstMatch
        for _ in 0..<8 where !element.isHittable {
            window.coordinate(withNormalizedOffset: CGVector(dx: 0.45, dy: 0.6))
                .press(forDuration: 0.05, thenDragTo: window.coordinate(withNormalizedOffset: CGVector(dx: 0.45, dy: 0.25)),
                       withVelocity: .default, thenHoldForDuration: 0.3)
        }
        XCTAssertTrue(element.isHittable, "\(element) never scrolled on screen")
    }

    /// A button, menu item, or static text with this label, wherever iOS put it.
    @MainActor
    private func anyControl(_ label: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label == %@ OR identifier == %@", label, label)).firstMatch
    }

    @MainActor
    private func assertExists(_ element: XCUIElement, timeout: TimeInterval = 8, _ message: String,
                              in app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.waitForExistence(timeout: timeout),
                      "\(message)\n--- hierarchy ---\n\(app.debugDescription)", file: file, line: line)
    }

    // MARK: Sign in

    @MainActor
    func testSignInWithTestAccount() {
        let app = launch(signedIn: false)
        let username = app.textFields["login.username"]
        assertExists(username, "No username field", in: app)
        username.tap()
        username.typeText("tester")
        let password = app.secureTextFields["login.password"]
        password.tap()
        password.typeText("shelf-tester-2026")
        app.buttons["login.submit"].tap()

        assertExists(app.staticTexts["Welcome back, Tess"], "Home should greet the signed-in tester", in: app)
    }

    @MainActor
    func testWrongPasswordShowsServerError() {
        let app = launch(signedIn: false)
        let username = app.textFields["login.username"]
        assertExists(username, "No username field", in: app)
        username.tap()
        username.typeText("tester")
        let password = app.secureTextFields["login.password"]
        password.tap()
        password.typeText("wrong")
        app.buttons["login.submit"].tap()

        let error = app.staticTexts["login.error"]
        assertExists(error, "No error shown", in: app)
        XCTAssertEqual(error.label, "Incorrect username or password")
    }

    // MARK: Home

    @MainActor
    func testHomeShowsPlaquesTurntableAndRecommendations() {
        let app = launch()
        assertExists(app.buttons["home.plaque.vinyl"], "No vinyl plaque", in: app)
        assertExists(app.staticTexts["Welcome back, Tess"], "No greeting", in: app)
        XCTAssertEqual(app.buttons["home.plaque.all"].label, "All: 12", "The total leads, without the want list")
        XCTAssertTrue(app.staticTexts["On the turntable"].exists)
        XCTAssertTrue(app.staticTexts["Recently Added"].exists)

        // Recommendations are built from the rated vinyl and books in the fixtures.
        let suggestion = app.buttons["home.suggestion.Fleetwood Mac - Tusk"]
        assertExists(suggestion, timeout: 20, "Tusk should be suggested from Rumours", in: app)
    }

    @MainActor
    func testLogAPlayFromHome() {
        let app = launch()
        let search = app.textFields["home.search"]
        assertExists(search, "No record search on Home", in: app)
        search.tap()
        search.typeText("Rumours")
        app.buttons["home.match.Fleetwood Mac - Rumours"].tap()
        assertExists(app.staticTexts["home.notice"], "Picking a record should log it", in: app)
        assertExists(app.buttons["home.played.Fleetwood Mac - Rumours"], "It should be on the played shelf", in: app)
    }

    @MainActor
    func testPlaqueOpensFilteredShelf() {
        let app = launch()
        let plaque = app.buttons["home.plaque.vinyl"]
        assertExists(plaque, "No vinyl plaque", in: app)
        plaque.tap()

        assertExists(app.navigationBars["Vinyl"], "Shelf should be filtered to vinyl", in: app)
        let count = app.staticTexts["shelf.count"]
        assertExists(count, "No count line", in: app)
        XCTAssertTrue(count.label.hasSuffix("records"), "Got: \(count.label)")
        XCTAssertTrue(app.buttons["shelf.item.Fleetwood Mac - Rumours"].exists)
        XCTAssertFalse(app.buttons["shelf.item.Andor"].exists, "TV shows must not appear under Vinyl")
    }

    // MARK: Shelf and detail

    @MainActor
    func testFilterChipsAndDetailEditing() {
        let app = launch()
        openTab("Shelf", in: app, expecting: app.buttons["shelf.chip.all"])
        assertExists(app.buttons["shelf.item.Andor"], "Andor should be on the unfiltered shelf", in: app)

        app.buttons["shelf.chip.show"].tap()
        assertExists(app.navigationBars["TV Shows"], "Chip should filter to shows", in: app)
        XCTAssertFalse(app.buttons["shelf.item.Superbad"].exists)

        app.buttons["shelf.item.Andor"].tap()
        assertExists(app.staticTexts["detail.title"], "Detail didn't open", in: app)

        // Rate it 3 and check the live value.
        let rating = app.otherElements["detail.rating"]
        assertExists(rating, timeout: 3, "No rating control", in: app)
        app.buttons["detail.star.3"].tap()
        XCTAssertTrue(waitForValue(rating, "3 of 5"), "Rating should update right away, got \(String(describing: rating.value))")

        // Tapping the same star again clears it.
        app.buttons["detail.star.3"].tap()
        XCTAssertTrue(waitForValue(rating, "Not rated"))

        // Change status from the chip menu.
        let status = app.buttons["detail.status"]
        XCTAssertTrue(status.exists)
        status.tap()
        let completed = anyControl("Completed", in: app)
        assertExists(completed, timeout: 3, "Status menu didn't open", in: app)
        completed.tap()
        XCTAssertTrue(waitForValue(status, "Completed"))
    }

    @MainActor
    func testLongTitleAndMissingCoverDontBreakTheShelf() {
        let app = launch()
        openTab("Shelf", in: app, expecting: app.buttons["shelf.chip.all"])
        tapScrollingIntoView(app.buttons["shelf.chip.audiobook"], in: app)
        let longOne = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'shelf.item.The Rise and Fall'")).firstMatch
        assertExists(longOne, "Long-titled audiobook missing", in: app)
        XCTAssertTrue(longOne.isHittable)
        longOne.tap()
        assertExists(app.staticTexts["detail.title"], "Detail didn't open", in: app)
    }

    @MainActor
    func testDeleteRemovesFromShelf() {
        let app = launch()
        openTab("Shelf", in: app, expecting: app.buttons["shelf.chip.all"])
        let castleRock = app.buttons["shelf.item.Castle Rock"]
        assertExists(castleRock, "Castle Rock missing", in: app)
        castleRock.tap()
        assertExists(app.staticTexts["detail.title"], "Detail didn't open", in: app)

        // Secondary toolbar actions may be folded into a "More" menu.
        var delete = anyControl("Delete", in: app)
        if !delete.waitForExistence(timeout: 2) {
            let more = app.buttons["More"].firstMatch
            assertExists(more, timeout: 3, "Neither Delete nor More in the toolbar", in: app)
            more.tap()
            delete = anyControl("Delete", in: app)
        }
        assertExists(delete, timeout: 3, "No Delete action", in: app)
        delete.tap()
        let confirm = anyControl("Remove", in: app)
        assertExists(confirm, timeout: 3, "No confirmation", in: app)
        confirm.tap()

        assertExists(app.buttons["shelf.item.Andor"], "Should be back on the shelf", in: app)
        XCTAssertFalse(app.buttons["shelf.item.Castle Rock"].exists)
    }

    // MARK: Turntable

    /// The widget's "Spin this" link: opens Turntable, logs once, offers Undo.
    @MainActor
    func testSpinLinkLogsThePlay() {
        let app = launch(extra: ["--mock-link=mediashelf://turntable?spin=00000000-0000-0000-0000-00000000B001"])
        let notice = app.staticTexts["turntable.notice"]
        assertExists(notice, "The link should log a play", in: app)
        XCTAssertEqual(notice.label, "Logged Fleetwood Mac - Rumours")
        assertExists(app.buttons["turntable.hero"], "The record should be on the platter", in: app)

        app.buttons["turntable.undo"].tap()
        XCTAssertTrue(app.buttons["turntable.hero"].waitForNonExistence(timeout: 5), "Undo should clear the platter")
    }

    @MainActor
    func testPickAndPlay() {
        let app = launch()
        let pick = app.buttons["turntable.pick"]
        openTab("Turntable", in: app, expecting: pick)
        pick.tap()
        let play = app.buttons["turntable.play.Fleetwood Mac - Rumours"]
        assertExists(play, timeout: 15, "No picks came back", in: app)
        scrollUp(to: play, in: app)
        play.tap()
        assertExists(app.staticTexts["turntable.notice"], "Playing a pick should log it", in: app)
    }

    // MARK: Search

    /// The Search tab is a search field in the tab bar on iOS 26. Tapping the
    /// tab presents it; what kind of element it is varies, so look for any
    /// text entry whose placeholder is the "Search vinyl" prompt.
    @MainActor
    private func openSearch(in app: XCUIApplication) -> XCUIElement {
        let prompt = NSPredicate(format: "placeholderValue BEGINSWITH 'Search' OR label BEGINSWITH 'Search '")
        let field = app.descendants(matching: .any)
            .matching(NSPredicate(format: "elementType == %d OR elementType == %d",
                                  XCUIElement.ElementType.searchField.rawValue,
                                  XCUIElement.ElementType.textField.rawValue))
            .matching(prompt)
            .firstMatch

        let byName = NSPredicate(format: "label == 'Search' OR identifier == 'Search'")
        for _ in 0..<3 {
            let tab = app.buttons.matching(byName).allElementsBoundByIndex.first { $0.isHittable }
                ?? app.buttons.matching(byName).firstMatch
            tab.tap()
            if field.waitForExistence(timeout: 4) { return field }
            // Some builds need a second tap to focus the presented field.
            if app.searchFields.firstMatch.waitForExistence(timeout: 1) { return app.searchFields.firstMatch }
        }
        XCTFail("Couldn't find the search field after opening the Search tab.\n\(app.debugDescription)")
        return field
    }

    @MainActor
    func testSearchAndAddToShelf() {
        let app = launch()
        let field = openSearch(in: app)
        field.tap()
        field.typeText("Tusk")

        let result = app.buttons["search.result.Fleetwood Mac - Tusk"]
        assertExists(result, "No Tusk result", in: app)
        result.tap()

        let add = app.buttons["preview.add"]
        assertExists(add, "No Add button", in: app)
        XCTAssertEqual(add.label, "Add to shelf")
        add.tap()
        XCTAssertTrue(waitForLabel(add, "On your shelf"))
        XCTAssertFalse(add.isEnabled)

        // On iPhone Duo it sits beside the screen, outside the navigation bar.
        app.buttons["BackButton"].firstMatch.tap()
        assertExists(result, "Should be back on the results", in: app)
        XCTAssertTrue(waitForValue(result, "On your shelf"))
    }

    @MainActor
    func testSearchChipsChangeTheType() {
        let app = launch()
        let field = openSearch(in: app)
        // Picking a chip centers it, which brings the next one into reach.
        for type in ["movie", "show", "book"] {
            let chip = app.buttons["search.chip.\(type)"]
            assertExists(chip, "Type chips should show before anything is typed", in: app)
            chip.tap()
            let selected = expectation(for: NSPredicate(format: "isSelected == true"), evaluatedWith: chip)
            wait(for: [selected], timeout: 5)
        }
        field.tap()
        field.typeText("Dune")
        assertExists(app.buttons["search.result.Children of Dune"], "Should search books", in: app)
    }

    @MainActor
    func testOwnedResultIsMarked() {
        let app = launch()
        let field = openSearch(in: app)
        field.tap()
        field.typeText("Rumours")
        let owned = app.buttons["search.result.Fleetwood Mac - Rumours"]
        assertExists(owned, "No Rumours result", in: app)
        XCTAssertTrue(waitForValue(owned, "On your shelf"), "Got: \(String(describing: owned.value))")
        let notOwned = app.buttons["search.result.Fleetwood Mac - Tusk"]
        if notOwned.exists {
            XCTAssertEqual(notOwned.value as? String, "Not on your shelf")
        }
    }

    // MARK: For You, Up Next, and Year in review

    @MainActor
    func testAskWhatToWatchAndAddAPick() {
        let app = launch()
        let pick = app.buttons["forYou.pick"]
        openTab("For You", in: app, expecting: pick)
        pick.tap()
        let add = app.buttons["forYou.add.Green Room"]
        assertExists(add, timeout: 15, "No picks came back", in: app)
        while !add.isHittable { app.swipeUp() }
        add.tap()
        let notice = app.staticTexts["forYou.notice"]
        assertExists(notice, "Adding a pick should say so", in: app)
        XCTAssertEqual(notice.label, "Added Green Room to Up Next")
    }

    @MainActor
    func testUpNextDownload() {
        let app = launch()
        app.buttons["home.upNext"].tap()
        let show = app.buttons["shelf.item.Severance"]
        assertExists(show, "Severance should be on Up Next", in: app)
        XCTAssertFalse(app.buttons["shelf.item.Andor"].exists, "What you already have stays off Up Next")
        show.tap()
        let download = app.buttons["download.request"]
        assertExists(download, "No Download button", in: app)
        download.tap()
        XCTAssertTrue(download.waitForNonExistence(timeout: 5), "Should change to Requested")
    }

    @MainActor
    func testYearInReviewOpensFromHome() {
        let app = launch()
        app.buttons["home.yearReview"].tap()
        assertExists(app.staticTexts["year.totals"], "Year in review didn't load", in: app)
        XCTAssertTrue(app.buttons["year.item.Superbad"].exists)
    }

    // MARK: Empty state and sign out

    @MainActor
    func testEmptyShelfStates() {
        let app = launch(extra: ["--mock-empty"])
        assertExists(app.staticTexts["Nothing on the shelf yet. Search to add something."], "No empty Home state", in: app)
        openTab("Shelf", in: app, expecting: app.buttons["shelf.chip.all"])
        assertExists(app.staticTexts["Empty shelf"], "No empty Shelf state", in: app)
    }

    @MainActor
    func testSignOutReturnsToLogin() {
        let app = launch()
        openTab("Settings", in: app, expecting: app.navigationBars["Settings"])
        // Last in the list. On iPhone Duo's outer display it starts below the
        // fold, and a list doesn't create rows until they're near the screen.
        let signOut = app.buttons["settings.signOut"]
        // Swipe the list itself. The unfolded Duo shows Settings as a sheet, and
        // swiping the whole app there never scrolled it.
        let list = app.descendants(matching: .any)["settings.list"].firstMatch
        for _ in 0..<4 where !(signOut.exists && signOut.isHittable) { list.swipeUp() }
        assertExists(signOut, "No Sign out button", in: app)
        signOut.tap()
        assertExists(app.textFields["login.username"], "Should land on sign in", in: app)
    }

    @MainActor
    func testChangePassword() {
        let app = launch()
        openTab("Settings", in: app, expecting: app.navigationBars["Settings"])
        app.buttons["settings.changePassword"].tap()
        let current = app.secureTextFields["password.current"]
        assertExists(current, "No current password field", in: app)

        func fill(_ id: String, _ text: String) {
            app.secureTextFields[id].tap()
            app.secureTextFields[id].typeText(text)
        }
        fill("password.current", "not-it")
        fill("password.new", "new-shelf-pass")
        fill("password.confirm", "new-shelf-pass")
        app.buttons["password.save"].tap()
        assertExists(app.staticTexts["Current password is wrong"], "Should say why", in: app)

        // Typing into a secure field that lost focus replaces what was there.
        fill("password.current", "shelf-tester-2026")
        app.buttons["password.save"].tap()
        assertExists(app.staticTexts["Password changed."], "Should confirm", in: app)
    }

    // MARK: Helpers

    @MainActor
    private func waitForValue(_ element: XCUIElement, _ expected: String, timeout: TimeInterval = 5) -> Bool {
        let predicate = NSPredicate(format: "value == %@", expected)
        return XCTWaiter().wait(for: [expectation(for: predicate, evaluatedWith: element)], timeout: timeout) == .completed
    }

    @MainActor
    private func waitForLabel(_ element: XCUIElement, _ expected: String, timeout: TimeInterval = 5) -> Bool {
        let predicate = NSPredicate(format: "label == %@", expected)
        return XCTWaiter().wait(for: [expectation(for: predicate, evaluatedWith: element)], timeout: timeout) == .completed
    }
}
