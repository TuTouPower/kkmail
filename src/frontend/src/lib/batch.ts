export const MUTATION_BATCH_SIZE = 50

export class ConcurrencyLimiter {
  private active = 0
  private readonly waiting: Array<() => void> = []
  private readonly limit: number

  constructor(limit: number) {
    this.limit = limit
  }

  async run<T>(work: () => Promise<T>): Promise<T> {
    if (this.active >= this.limit) {
      await new Promise<void>((resolve) => this.waiting.push(resolve))
    }
    this.active += 1
    try {
      return await work()
    } finally {
      this.active -= 1
      this.waiting.shift()?.()
    }
  }
}

export const mutationLimiter = new ConcurrencyLimiter(MUTATION_BATCH_SIZE)
