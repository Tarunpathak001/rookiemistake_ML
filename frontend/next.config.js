/** @type {import('next').NextConfig} */
const backendUrl = (process.env.BACKEND_URL || 'http://localhost:3001').replace(/\/$/, '');

const nextConfig = {
  output: 'standalone',
  allowedDevOrigins: ['192.168.56.1', '192.168.56.1:3000'],
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
