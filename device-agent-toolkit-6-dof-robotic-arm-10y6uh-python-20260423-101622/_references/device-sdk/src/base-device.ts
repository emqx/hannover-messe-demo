import type { DeviceCommandMessage, DeviceConnectionStatus } from "@device-agent/shared";
import { DeviceClient } from "./client";
import type {
  BaseDeviceOptions,
  DeviceMetadataProvider,
  DeviceResponseInit,
  MaybePromise,
} from "./types";

export abstract class BaseDevice<State extends Record<string, unknown>> {
  protected readonly client: DeviceClient;
  protected state: State;

  constructor(options: BaseDeviceOptions<State>) {
    this.state = options.initialState;
    this.client = new DeviceClient(options);
    this.client.setStatusProvider(() => this.getReportedState());
    this.client.setConnectionListeners({
      onConnect: () => {
        options.onConnect?.();
        void this.onConnected();
      },
      onDisconnect: (reason) => {
        options.onDisconnect?.(reason);
        void this.onDisconnected(reason);
      },
      onError: (error) => {
        options.onError?.(error);
        void this.onError(error);
      },
    });
    this.client.setCommandHandler((command) => this.handleCommand(command));
  }

  get topics() {
    return this.client.topics;
  }

  get currentState(): State {
    return this.state;
  }

  async start(): Promise<void> {
    await this.client.connect();
  }

  async stop(): Promise<void> {
    await this.client.disconnect();
  }

  protected setState(nextState: State): State {
    this.state = nextState;
    return this.state;
  }

  protected patchState(patch: Partial<State>): State {
    this.state = {
      ...this.state,
      ...patch,
    };
    return this.state;
  }

  protected setMetadataProvider(provider: DeviceMetadataProvider | null): void {
    this.client.setMetadataProvider(provider);
  }

  protected getReportedState(): Record<string, unknown> {
    return this.state;
  }

  protected async publishStateSnapshot(type = "state"): Promise<void> {
    const state = this.getReportedState();
    await this.client.sendStatus("online", state);
    await this.client.sendTelemetry(type, state);
  }

  protected async sendTelemetry(
    type: string,
    data: Record<string, unknown>,
    metadata?: Record<string, unknown>,
  ): Promise<void> {
    await this.client.sendTelemetry(type, data, { metadata });
  }

  protected async sendEvent(eventName: string, extraData?: Record<string, unknown>): Promise<void> {
    await this.client.sendEvent(eventName, extraData);
  }

  protected async sendStatus(
    status: DeviceConnectionStatus,
    state?: Record<string, unknown>,
    metadata?: Record<string, unknown>,
  ): Promise<void> {
    await this.client.sendStatus(status, state, { metadata });
  }

  protected async sendTelemetryMessage(message: {
    type: string;
    data: Record<string, unknown>;
    ts?: number;
    metadata?: Record<string, unknown>;
  }): Promise<void> {
    await this.client.sendTelemetryMessage(message);
  }

  protected async sendResponse(requestId: string, response: DeviceResponseInit): Promise<void> {
    await this.client.sendResponse(requestId, response);
  }

  protected async sendResponseMessage(message: {
    code: number;
    msg: string;
    requestId: string;
    data?: unknown;
    ts?: number;
    metadata?: Record<string, unknown>;
  }): Promise<void> {
    await this.client.sendResponseMessage(message);
  }

  protected async onConnected(): Promise<void> {}

  protected async onDisconnected(_reason?: unknown): Promise<void> {}

  protected async onError(_error: Error): Promise<void> {}

  protected abstract handleCommand(
    command: DeviceCommandMessage,
  ): MaybePromise<undefined | DeviceResponseInit>;
}
