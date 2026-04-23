export interface VisionFrameRef {
  frameId: string;
  capturedAt: string;
  source?: string;
}

export interface VisionFrameUploadRequest {
  sessionId: string;
  deviceId?: string;
  capturedAt?: string;
  mimeType: string;
  imageBase64: string;
  source?: string;
}

export interface VisionFrameUploadResponse extends VisionFrameRef {
  mimeType: string;
  width?: number;
  height?: number;
}

export interface VisionAnalysisResult {
  summary: string;
  objects: string[];
  text: string;
  notes: string[];
  confidence: "low" | "medium" | "high";
  capturedAt: string;
  frameIds: string[];
}
