// A-7: the Shape Detection API is not in TypeScript's DOM library. Declared here, and always feature-detected
// with `'BarcodeDetector' in window` before use (it is missing in Firefox and on iOS Safari).
interface DetectedBarcode {
  readonly rawValue: string
  readonly format: string
  readonly boundingBox: DOMRectReadOnly
  readonly cornerPoints: ReadonlyArray<{ x: number; y: number }>
}

interface BarcodeDetectorOptions {
  formats?: string[]
}

declare class BarcodeDetector {
  constructor(options?: BarcodeDetectorOptions)
  static getSupportedFormats(): Promise<string[]>
  detect(source: ImageBitmapSource): Promise<DetectedBarcode[]>
}
