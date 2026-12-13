/**
 * Inventory service: classes, decorators, generics, accessors and members of every kind.
 */
import {Injectable, Inject} from '@angular/core';
import type {Logger} from './logger';

export const TOKEN = Symbol('inventory');

function logged(target: object, key: string | symbol, descriptor: PropertyDescriptor): PropertyDescriptor {
  return descriptor;
}

function sealed<T extends {new (...args: any[]): object}>(constructor: T): T {
  Object.seal(constructor);
  return constructor;
}

export interface Item {
  readonly id: string;
  name: string;
  price?: number;
  tags: string[];
}

export abstract class Repository<T extends {id: string}, K = string> {
  protected readonly items = new Map<K, T>();
  private static instances = 0;
  static #registry: Repository<any>[] = [];
  declare readonly kind: string;
  accessor version = 1;
  #secret?: string;
  [key: string]: unknown;

  static {
    Repository.instances = 0;
  }

  constructor(protected readonly logger: Logger, @Inject(TOKEN) private name = 'default') {
    Repository.instances++;
    Repository.#registry.push(this);
  }

  abstract validate(item: T): boolean;

  get size(): number {
    return this.items.size;
  }

  set label(value: string) {
    this.#secret = value;
  }

  find(id: K): T | undefined;
  find(predicate: (item: T) => boolean): T | undefined;
  find(query: K | ((item: T) => boolean)): T | undefined {
    if (typeof query === 'function') {
      for (const item of this.items.values()) {
        if (query(item)) return item;
      }
      return undefined;
    }
    return this.items.get(query);
  }

  @logged
  public async *entries(): AsyncGenerator<[K, T]> {
    for (const entry of this.items) {
      yield entry;
    }
  }

  protected static create<R extends Repository<any>>(this: new (logger: Logger) => R, logger: Logger): R {
    return new this(logger);
  }

  override toString(): string {
    return `${this.name}: ${this.size} item(s)`;
  }

  #check(item: T): asserts item is T & {checked: true} {
    if (!(#secret in this)) {
      throw new Error('no secret');
    }
  }
}

@sealed
@Injectable({providedIn: 'root'})
export class ItemRepository extends Repository<Item> implements Iterable<Item> {
  private cache: Item[] | null = null;
  readonly 'quoted-name' = true;
  123 = 'numeric';
  [Symbol.toStringTag] = 'ItemRepository';

  constructor(logger: Logger) {
    super(logger, 'items');
  }

  validate(item: Item): boolean {
    return item.name.length > 0 && (item.price ?? 0) >= 0;
  }

  *[Symbol.iterator](): Iterator<Item> {
    yield* this.items.values();
  }

  async load(source: () => Promise<Item[]>): Promise<void> {
    const loaded = await source();
    loaded.forEach((item) => this.items.set(item.id, item));
    this.cache = null;
  }
}

const Mixin = <TBase extends new (...args: any[]) => {}>(Base: TBase) =>
  class extends Base {
    timestamp = Date.now();
  };

export default class Timestamped extends Mixin(Object) {}

let anonymous = class<T> {
  constructor(public value: T) {}
};

export {anonymous as Anonymous};
