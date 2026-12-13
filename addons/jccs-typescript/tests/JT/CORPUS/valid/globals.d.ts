/// <reference lib="dom" />
/// <reference path="./other.d.ts" />
export as namespace MyLibrary;

declare global {
  interface Window {
    myLibrary: typeof import('./index');
  }
  var __DEV__: boolean;
  function globalHelper(value: string): void;
}

declare module 'untyped-module';

declare module 'events' {
  export class EventEmitter {
    on(event: string, listener: (...args: any[]) => void): this;
    off(event: string, listener: (...args: any[]) => void): this;
    static defaultMaxListeners: number;
  }
  export default EventEmitter;
}

declare module '*.svg' {
  const content: string;
  export default content;
}

export declare function overloaded(value: string): string;
export declare function overloaded(value: number): number;
export function plain(): void;

export declare class Widget<T = unknown> {
  private constructor();
  readonly id: string;
  protected state: T;
  static create<T>(state: T): Widget<T>;
  get value(): T;
  set value(next: T);
  render(target?: HTMLElement): void;
}

export interface Options {
  readonly name: string;
  verbose?: boolean;
  callback(error: Error | null): void;
  [extra: string]: unknown;
}

export type Handler = (options: Options) => Promise<void>;
export declare const enum Mode {
  Fast = 'fast',
  Safe = 'safe',
}
export declare namespace Internal {
  const version: string;
  function reset(): void;
  namespace Nested {
    type Pair<A, B> = [A, B];
  }
}
declare let config: Options;
declare var legacyGlobal: any;
export = Internal;
