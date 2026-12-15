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
import PDFKit

func recognize(_ image: CGImage) throws -> String {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

do {
    if url.pathExtension.lowercased() == "pdf" {
        guard let pdf = PDFDocument(url: url), !pdf.isLocked, (1...40).contains(pdf.pageCount) else { exit(1) }
        for i in 0..<pdf.pageCount {
            try autoreleasepool {
                guard let page = pdf.page(at: i) else { exit(1) }
                let rect = page.bounds(for: .cropBox)
                guard rect.width > 0, rect.height > 0 else { exit(1) }
                let scale = 2800 / max(rect.width, rect.height)
                let size = CGSize(width: rect.width * scale, height: rect.height * scale)
                let thumbnail = page.thumbnail(of: size, for: .cropBox)
                guard let image = thumbnail.cgImage(forProposedRect: nil, context: nil, hints: nil) else { exit(1) }
                if i > 0 { print("\u{c}", terminator: "") }
                print(try recognize(image))
            }
        }
    } else {
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 4096]
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { exit(1) }
        print(try recognize(image))
    }
} catch {
    fputs("Local OCR failed\n", stderr)
    exit(1)
}
