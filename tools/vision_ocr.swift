// macOS local Vision OCR; writes only to stdout, no model/network API.
import Foundation
import Vision
import ImageIO
import Darwin

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: swift tools/vision_ocr.swift image.jpg\n", stderr)
    exit(2)
}
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard url.standardizedFileURL.path == url.resolvingSymlinksInPath().path,
      let attrs = try? FileManager.default.attributesOfItem(atPath: url.path),
      attrs[.type] as? FileAttributeType == .typeRegular,
      attrs[.referenceCount] as? Int == 1 else {
    fputs("Expected a regular image without links\n", stderr)
    exit(1)
}
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
request.usesLanguageCorrection = false
let handler = VNImageRequestHandler(url: url, options: [:])
do {
    try handler.perform([request])
    for observation in request.results ?? [] {
        if let candidate = observation.topCandidates(1).first { print(candidate.string) }
    }
} catch {
    fputs("OCR failed: \(error)\n", stderr)
    exit(1)
}
