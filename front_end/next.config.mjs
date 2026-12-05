import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Pin the project root to front_end; otherwise the lockfile in the repo root makes Next resolve packages from there
  turbopack: {
    root: dirname(fileURLToPath(import.meta.url)),
  },
  typescript: {
    ignoreBuildErrors: true,
  },
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'vm.deklenn.dev', // Whitelist your own server!
      },
      // Keep localhost here if you test locally
      {
        protocol: 'http',
        hostname: 'localhost', 
      }
    ],
  },
}

export default nextConfig
