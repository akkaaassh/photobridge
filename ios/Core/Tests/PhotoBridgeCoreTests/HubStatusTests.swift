import Foundation
import Testing
@testable import PhotoBridgeCore

/// The app must work with a PC that does not send the newer numbers yet.
struct HubStatusTests {
    private func read(_ json: String) throws -> HubStatus { try JSONDecoder().decode(HubStatus.self, from: Data(json.utf8)) }

    @Test func olderPC() throws {
        let status = try read(#"{"protocol":2,"pending":3,"ready":true,"hub":"HOME-PC","files":12}"#)
        #expect(status == HubStatus(ready: true, hub: "HOME-PC", files: 12))
        #expect(status.stored == nil && status.pixel == nil)
    }
    @Test func newerPC() throws {
        let status = try read(#"{"ready":true,"hub":"HOME-PC","files":12,"stored":40,"pixel":{"name":"Pixel","online":true,"last_seen":1790000000,"free_bytes":5,"battery":80,"charging":1,"delivered":7}}"#)
        #expect(status.stored == 40 && status.pixel?.delivered == 7 && status.pixel?.charging == 1)
    }
    @Test func noPixelPaired() throws {
        #expect(try read(#"{"ready":true,"hub":"HOME-PC","files":0,"stored":0,"pixel":null}"#).pixel == nil)
    }
}
