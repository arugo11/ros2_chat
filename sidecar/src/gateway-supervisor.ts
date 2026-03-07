import type { DiscordAdapter } from "@chat-adapter/discord";
import type { Logger } from "chat";

export interface GatewaySnapshot {
  connected: boolean;
  message: string;
}

export class GatewaySupervisor {
  private abortController: AbortController | null = null;
  private connected = false;
  private loopPromise: Promise<void> | null = null;
  private message = "Gateway not started";
  private running = false;

  constructor(
    private readonly adapter: DiscordAdapter,
    private readonly durationMs: number,
    private readonly logger: Logger
  ) {}

  start(): void {
    if (this.loopPromise) {
      return;
    }
    this.running = true;
    this.loopPromise = this.runLoop();
  }

  async stop(): Promise<void> {
    this.running = false;
    this.abortController?.abort();
    if (this.loopPromise) {
      await this.loopPromise;
    }
    this.loopPromise = null;
    this.connected = false;
    this.message = "Gateway stopped";
  }

  snapshot(): GatewaySnapshot {
    return {
      connected: this.connected,
      message: this.message
    };
  }

  private async runLoop(): Promise<void> {
    while (this.running) {
      let listenerTask: Promise<unknown> | null = null;
      this.abortController = new AbortController();

      try {
        const response = await this.adapter.startGatewayListener(
          {
            waitUntil: (task) => {
              listenerTask = task.catch((error) => {
                this.logger.error("Discord Gateway background task failed", {
                  error: String(error)
                });
              });
            }
          },
          this.durationMs,
          this.abortController.signal
        );

        if (!response.ok) {
          this.connected = false;
          this.message = await response.text();
          await delay(2000);
          continue;
        }

        this.connected = true;
        this.message = `Gateway listening for ${Math.round(this.durationMs / 1000)} seconds`;
        if (listenerTask) {
          await listenerTask;
        }
      } catch (error) {
        this.connected = false;
        this.message = `Gateway listener error: ${String(error)}`;
        this.logger.error("Discord Gateway listener crashed", {
          error: String(error)
        });
      } finally {
        this.connected = false;
      }

      if (!this.running) {
        break;
      }

      this.message = "Gateway restarting";
      await delay(1000);
    }
  }
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
