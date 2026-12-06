import SwiftUI
import React
import React_RCTAppDelegate
import ReactAppDependencyProvider
import Sparkle

@main
struct PartyApp: App {
  @NSApplicationDelegateAdaptor(AppDelegate.self) var appDelegate

  // Sparkle checks the appcast hourly and installs a newer build when the app quits
  // (SUFeedURL and the rest are in Info.plist). The menu item checks now.
  private let updater = SPUStandardUpdaterController(
    startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)

  var body: some Scene {
    Window("Party", id: "main") {
      // UNDER THE TITLE BAR, not below it (2026-12-06): placed below it, React Native
      // read every click about a title bar's height off, so the buttons at the top of a
      // page (Back, the menu) never got theirs. The app pads its top by the title bar
      // instead (src/safeArea.macos.ts).
      ReactNativeView(factory: appDelegate.reactNativeFactory)
        .ignoresSafeArea()
        .frame(minWidth: 820, minHeight: 520)
    }
    .defaultSize(width: 1200, height: 780)
    .commands {
      CommandGroup(after: .appInfo) {
        Button("Check for Updates…") { updater.checkForUpdates(nil) }
      }
    }
  }
}

// MARK: - App Delegate

class AppDelegate: NSObject, NSApplicationDelegate {
  private let reactNativeDelegate: ReactNativeDelegate
  let reactNativeFactory: RCTReactNativeFactory

  override init() {
    let delegate = ReactNativeDelegate()
    let factory = RCTReactNativeFactory(delegate: delegate)
    delegate.dependencyProvider = RCTAppDependencyProvider()

    reactNativeDelegate = delegate
    reactNativeFactory = factory
    super.init()
  }

  // HOW AN AGENT LOOKS AT THE RUNNING APP (as Gus's Mac app does): `kill -USR1 <pid>`
  // draws each visible window into /tmp/party-live/window-N.png. Nothing comes to the
  // front and no screen-recording permission is needed.
  private var snapshotSignal: DispatchSourceSignal?
  private var clickSignal: DispatchSourceSignal?

  func applicationDidFinishLaunching(_ notification: Notification) {
    signal(SIGUSR1, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
    source.setEventHandler {
      let dir = URL(fileURLWithPath: "/tmp/party-live")
      try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
      for (i, window) in NSApp.windows.filter({ $0.isVisible }).enumerated() {
        // The layer tree is drawn, not the view: React Native's views are layer-hosted,
        // and `cacheDisplay` gives a blank sheet for those.
        guard let view = window.contentView, let layer = view.layer else { continue }
        let scale = window.backingScaleFactor
        let w = Int(view.bounds.width * scale), h = Int(view.bounds.height * scale)
        guard let ctx = CGContext(
          data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
          space: CGColorSpaceCreateDeviceRGB(),
          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { continue }
        ctx.translateBy(x: 0, y: CGFloat(h))
        ctx.scaleBy(x: scale, y: -scale)
        layer.render(in: ctx)
        guard let image = ctx.makeImage() else { continue }
        try? NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])?
          .write(to: dir.appendingPathComponent("window-\(i).png"))
      }
    }
    source.resume()
    snapshotSignal = source

    // And how it clicks: write "x y" (points from the window's top left, as in the
    // snapshot at half size) to /tmp/party-live/click, then `kill -USR2 <pid>`.
    signal(SIGUSR2, SIG_IGN)
    let click = DispatchSource.makeSignalSource(signal: SIGUSR2, queue: .main)
    click.setEventHandler {
      guard let text = try? String(contentsOfFile: "/tmp/party-live/click", encoding: .utf8),
            let window = NSApp.windows.first(where: { $0.isVisible }),
            let view = window.contentView else { return }
      let xy = text.split(whereSeparator: { " \n".contains($0) }).compactMap { Double($0) }
      guard xy.count == 2 else { return }
      let at = NSPoint(x: xy[0], y: Double(view.bounds.height) - xy[1])
      for (type, count) in [(NSEvent.EventType.leftMouseDown, 1), (.leftMouseUp, 1)] {
        if let e = NSEvent.mouseEvent(
          with: type, location: at, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
          windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: count, pressure: 1) {
          window.sendEvent(e)
        }
      }
    }
    click.resume()
    clickSignal = click
  }
}

// MARK: - React Native Delegate

class ReactNativeDelegate: RCTDefaultReactNativeFactoryDelegate {
  override func sourceURL(for bridge: RCTBridge) -> URL? {
    bundleURL()
  }

  override func bundleURL() -> URL? {
#if DEBUG
    RCTBundleURLProvider.sharedSettings().jsBundleURL(forBundleRoot: "index")
#else
    Bundle.main.url(forResource: "main", withExtension: "jsbundle")
#endif
  }
}

// MARK: - React Native SwiftUI View

struct ReactNativeView: NSViewRepresentable {
  let factory: RCTReactNativeFactory

  func makeNSView(context: Context) -> NSView {
    // `defaults write com.sapidlabs.party server http://host:8141` (and `token`) connect
    // a first launch without typing; otherwise the first screen asks, as on the phone.
    let d = UserDefaults.standard
    return factory.rootViewFactory.view(
      withModuleName: "Party",
      initialProperties: ["server": d.string(forKey: "server") ?? "", "token": d.string(forKey: "token") ?? ""])
  }

  func updateNSView(_ nsView: NSView, context: Context) {}
}
