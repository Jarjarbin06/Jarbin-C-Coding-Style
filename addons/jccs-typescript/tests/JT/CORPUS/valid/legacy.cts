import path = require('path');

class Counter {
  private value = 0;

  increment(by = 1): number {
    this.value += by;
    return this.value;
  }
}

export = {Counter, join: path.join};
