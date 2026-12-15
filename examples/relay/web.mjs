import { writeFile } from "node:fs/promises"
import { createServer } from "vite"

const [api, ready] = process.argv.slice(2)
const server = await createServer({
  configFile: false,
  envDir: false,
  logLevel: "warn",
  server: {
    host: "127.0.0.1",
    port: 0,
    proxy: { "/api": api },
    fs: { allow: [process.cwd()] },
  },
})
await server.listen()
await writeFile(ready, String(server.httpServer.address().port))
