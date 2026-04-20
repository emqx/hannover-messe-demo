export const SDK_GENERATION_LANGUAGES = ["nodejs", "bun", "python", "c"] as const;
export type SdkGenerationLanguage = (typeof SDK_GENERATION_LANGUAGES)[number];

export const SDK_TOOLKIT_LANGUAGES = ["nodejs", "bun", "python", "c"] as const;
export type SdkToolkitLanguage = (typeof SDK_TOOLKIT_LANGUAGES)[number];

export interface ToolkitMqttAuth {
  username: string;
  password: string;
}

export interface CreateToolkitBundleRequest {
  namespace: string;
  productId: string;
  deviceId: string;
  deviceName?: string;
  language: SdkToolkitLanguage;
}

export interface CreateToolkitBundleResponse {
  bundleId: string;
  bundleZipUrl: string;
  sourceDir: string;
  downloadName: string;
}
