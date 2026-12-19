// Renders a page with the Mac's built-in WebKit and saves a PNG. No browser download needed.
// Usage: swift shot.swift <url> <out.png> [width height] [dark] [wait-seconds]
import AppKit
import WebKit

let a = CommandLine.arguments
let url = URL(string: a[1])!, out = a[2]
let w = a.count > 4 ? Double(a[3])! : 2540, h = a.count > 4 ? Double(a[4])! : 1520
let dark = a.contains("dark")
let wait = Double(a.last!) ?? 8

final class Shooter: NSObject, WKNavigationDelegate {
  let view: WKWebView
  override init() {
    // In every frame of the site itself: no analytics, no consent banner, and scroll to SHOT_SCROLL pixels if set.
    let scroll = Int(ProcessInfo.processInfo.environment["SHOT_SCROLL"] ?? "0") ?? 0
    let js = "if (location.hostname === 'nascent.today') { try { localStorage.setItem('nascent-consent', 'denied'); } catch (e) {} " +
             "addEventListener('DOMContentLoaded', function () { document.querySelectorAll('.topbar, .tabs').forEach(function (e) { e.style.setProperty('background', 'var(--bg)', 'important'); }); }); " +
             "if (window !== top && \(scroll)) addEventListener('load', function () { setTimeout(function () { scrollTo(0, \(scroll)); }, 1500); }); }"
    let conf = WKWebViewConfiguration()
    conf.websiteDataStore = .nonPersistent()
    conf.userContentController.addUserScript(WKUserScript(source: js, injectionTime: .atDocumentStart, forMainFrameOnly: false))
    view = WKWebView(frame: NSRect(x: 0, y: 0, width: w, height: h), configuration: conf)
    super.init()
    view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
    view.navigationDelegate = self
    if url.isFileURL { view.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent()) } else { view.load(URLRequest(url: url)) }
  }
  func webView(_ v: WKWebView, didFinish n: WKNavigation!) {
    DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
      let c = WKSnapshotConfiguration(); c.rect = NSRect(x: 0, y: 0, width: w, height: h); c.snapshotWidth = NSNumber(value: w)
      v.takeSnapshot(with: c) { img, err in
        guard let img = img, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { print("failed: \(String(describing: err))"); exit(1) }
        try! png.write(to: URL(fileURLWithPath: out)); print("saved \(out) \(rep.pixelsWide)x\(rep.pixelsHigh)"); exit(0)
      }
    }
  }
  func webView(_ v: WKWebView, didFail n: WKNavigation!, withError e: Error) { print("load failed: \(e)"); exit(1) }
  func webView(_ v: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { print("load failed: \(e)"); exit(1) }
}
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let s = Shooter()
app.run()
