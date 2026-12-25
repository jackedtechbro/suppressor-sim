// Reads a setup as JSON on stdin and prints its estimate, so the command line and the app share one model.
import { estimate } from './rom.mjs'

let text = ''
for await (const part of process.stdin) text += part
try {
  process.stdout.write(JSON.stringify(estimate(JSON.parse(text))))
} catch (error) {
  process.stdout.write(JSON.stringify({ error: error.message }))
}
