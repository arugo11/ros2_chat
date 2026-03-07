export interface SidecarAttachment {
  content_type: string;
  filename: string;
  size_bytes: number;
  url: string;
}

export interface SidecarMessageEvent {
  adapter_name: string;
  attachments: SidecarAttachment[];
  channel_id: string;
  is_dm: boolean;
  is_mention: boolean;
  message_id: string;
  text: string;
  thread_id: string;
  type: "message";
  user_id: string;
  user_name: string;
}

export interface SidecarEventEnvelope {
  event: SidecarMessageEvent;
  id: number;
}

type Listener = (envelope: SidecarEventEnvelope) => void;

export class SidecarEventBus {
  private readonly bufferSize: number;
  private currentId = 0;
  private readonly listeners = new Set<Listener>();
  private readonly ringBuffer: SidecarEventEnvelope[] = [];

  constructor(bufferSize = 500) {
    this.bufferSize = bufferSize;
  }

  publish(event: SidecarMessageEvent): SidecarEventEnvelope {
    const envelope = {
      id: ++this.currentId,
      event
    };
    this.ringBuffer.push(envelope);
    if (this.ringBuffer.length > this.bufferSize) {
      this.ringBuffer.shift();
    }
    for (const listener of this.listeners) {
      listener(envelope);
    }
    return envelope;
  }

  replaySince(lastSeenId: number): SidecarEventEnvelope[] {
    return this.ringBuffer.filter((envelope) => envelope.id > lastSeenId);
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
}
