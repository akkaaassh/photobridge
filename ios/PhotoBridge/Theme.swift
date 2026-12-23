import SwiftUI

extension Font {
    /// Figtree, growing with the text size chosen in Settings.
    static func fig(_ size: CGFloat, _ weight: Weight = .regular, _ style: TextStyle = .body) -> Font {
        let name = switch weight { case .bold: "Figtree-Bold"; case .semibold: "Figtree-SemiBold"; case .medium: "Figtree-Medium"; default: "Figtree-Regular" }
        return .custom(name, size: size, relativeTo: style)
    }
    static let row = fig(17, .semibold), body15 = fig(15, .regular, .subheadline), button = fig(17, .bold)
}

extension Text {
    /// Screen titles and section titles, read out as headings.
    func heading(_ size: CGFloat) -> some View {
        font(.fig(size, .bold, size > 30 ? .largeTitle : .title2)).tracking(size > 30 ? -0.8 : size > 26 ? -0.6 : -0.4)
            .foregroundStyle(.ink).accessibilityAddTraits(.isHeader)
    }
}

/// Shrinks a little while pressed and springs back.
struct Press: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var still
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.contentShape(.rect)
            .scaleEffect(configuration.isPressed && !still ? 0.955 : 1)
            .opacity(configuration.isPressed && still ? 0.7 : 1)
            .animation(.spring(duration: 0.28, bounce: 0.35), value: configuration.isPressed)
    }
}

/// The one full-width button of a panel or page.
struct MainButton: View {
    let title: String
    var color = Color.kumkum
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(title).font(.button).foregroundStyle(.white).multilineTextAlignment(.center)
                .frame(maxWidth: .infinity, minHeight: 54).padding(.horizontal, 12).background(color, in: .rect(cornerRadius: 16))
        }
        .buttonStyle(Press())
    }
}

/// A small button on a card.
struct SmallButton: View {
    let title: String
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(title).font(.fig(15, .bold, .subheadline)).foregroundStyle(.ink)
                .padding(.horizontal, 18).frame(minHeight: 44).background(.raised, in: .capsule)
        }
        .buttonStyle(Press())
    }
}

/// Something needs the owner. Never red: red is the brand colour.
struct Notice: View {
    let text: String, action: String
    let perform: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: "exclamationmark.triangle").foregroundStyle(.amber).accessibilityHidden(true)
                Text(text).font(.row).foregroundStyle(.ink).fixedSize(horizontal: false, vertical: true)
            }
            SmallButton(title: action, action: perform)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(20)
        .background(.card, in: .rect(cornerRadius: 24))
    }
}

struct Rule: View { var body: some View { Color.rule.frame(height: 1).accessibilityHidden(true) } }

/// A page with a large title that scrolls under the bars.
struct Page<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text(title).heading(32).padding(.top, 16).padding(.bottom, 20)
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 20).padding(.bottom, 28)
        }
        .background(.page)
    }
}

extension Int { var many: String { self == 1 ? "1 photo" : "\(formatted()) photos" } }
extension Date {
    /// "Today, 8:30 pm" or "3 Dec 2025, 8:30 pm". Photos have no names, so this is their title.
    var said: String {
        let calendar = Calendar.current, time = formatted(date: .omitted, time: .shortened)
        if calendar.isDateInToday(self) { return "Today, \(time)" }
        if calendar.isDateInYesterday(self) { return "Yesterday, \(time)" }
        let day = calendar.isDate(self, equalTo: .now, toGranularity: .year) ? formatted(.dateTime.day().month()) : formatted(.dateTime.day().month().year())
        return "\(day), \(time)"
    }
}

/// The colours of the design, with their light and dark values in the asset catalog.
extension ShapeStyle where Self == Color {
    static var kumkum: Color { Color("Kumkum") }
    /// Lighter in dark mode, for small text and icons.
    static var kumkumText: Color { Color("KumkumText") }
    static var page: Color { Color("Page") }
    static var card: Color { Color("Card") }
    static var raised: Color { Color("Raised") }
    static var ink: Color { Color("Ink") }
    static var ink2: Color { Color("Ink2") }
    static var rule: Color { Color("Rule") }
    static var off: Color { Color("Off") }
    static var neutral: Color { Color("Neutral") }
    static var amber: Color { Color("Amber") }
    static var shell: Color { Color("Case") }
}
