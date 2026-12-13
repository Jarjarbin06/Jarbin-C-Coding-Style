// Type syntax: conditional, mapped and template literal types, tuples, predicates and declarations.
export type Primitive = string | number | bigint | boolean | symbol | null | undefined;

type Leading =
  | {kind: 'circle'; radius: number}
  | {kind: 'square'; side: number}
  | {kind: 'rect'; width: number; height: number};

type Both = & {a: 1} & {b: 2};

export type DeepReadonly<T> = T extends Primitive
  ? T
  : T extends Array<infer U>
    ? ReadonlyArray<DeepReadonly<U>>
    : {readonly [K in keyof T]: DeepReadonly<T[K]>};

type Mutable<T> = {-readonly [P in keyof T]-?: T[P]};
type Optional<T> = {+readonly [P in keyof T]+?: T[P]};
type Getters<T> = {[K in keyof T as `get${Capitalize<string & K>}`]: () => T[K]};

type FirstString<T> = T extends [infer S extends string, ...unknown[]] ? S : never;
type Unpacked<T> = T extends (infer U)[] ? U : T extends (...args: any[]) => infer R ? R : T extends Promise<infer P> ? P : T;

type EventName<T extends string> = `${T}Changed` | `on${Uppercase<T>}`;
type Id = `id-${number}`;

type Point = [x: number, y: number, z?: number];
type Rest = [first: string, ...rest: number[]];
type Anonymous = [string, number?, ...boolean[]];
type Matrix = number[][];
type Lookup = Item['tags'][number];

interface Item {
  tags: string[];
}

declare const unique: unique symbol;
type Keys = keyof typeof config;
type Config = typeof import('./config');
type Loader = import('./loader').Loader<string>;
type Ctor = abstract new () => object;
type Factory<T> = new (...args: any[]) => T;
type Callback = (error: Error | null, value?: string) => void;
type Generic = <T>(value: T) => T;
type ThisType = (this: Window, event: Event) => any;
type Parenthesized = (string | number)[];
type Literal = 'a' | "b" | 42 | -1 | 0x1f | true | false | 10n;

const config = {debug: true, level: 3} as const;

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function assertDefined<T>(value: T, message?: string): asserts value is NonNullable<T> {
  if (value === undefined || value === null) {
    throw new Error(message ?? 'undefined');
  }
}

function assertTruthy(value: unknown): asserts value {}

class Guard {
  isSelf(): this is Guard {
    return true;
  }
}

interface Callable {
  (value: string): number;
  new (value: string): Callable;
  <T>(value: T): T;
  readonly [index: number]: string;
  method?(): void;
  get accessor(): string;
  set accessor(value: string);
  'quoted-key': boolean;
}

interface Extended extends Callable, Iterable<string> {
  extra: Map<string, Set<Array<number>>>;
}

type Variance<in I, out O, in out IO> = (input: I) => [O, IO];

function constGeneric<const T extends readonly unknown[]>(values: T): T {
  return values;
}

export const enum Direction {
  Up = 1,
  Down,
  Left = 'LEFT',
  Right = Left.length,
}

enum Flags {
  None = 0,
  A = 1 << 0,
  B = 1 << 1,
  AB = A | B,
}

declare enum Ambient {
  X,
}

export namespace Geometry.Shapes {
  export const origin: Point = [0, 0];

  export function area(shape: Leading): number {
    switch (shape.kind) {
      case 'circle':
        return Math.PI * shape.radius ** 2;
      case 'square':
        return shape.side ** 2;
      default:
        return shape.width * shape.height;
    }
  }
}

module Legacy {
  export let counter = 0;
}

let satisfied = {width: 1, height: 2} satisfies Record<string, number>;
let asserted = <HTMLElement>document.body;
let nonNull = document.getElementById('app')!.textContent!;
let instantiated = Array<string>;
let shifted = (Flags.AB >> 1) >>> 0;
let compared = Flags.A >= Flags.B;
let generic: Map<string, Array<Set<number>>>= new Map();
export type {Item as PublicItem};
