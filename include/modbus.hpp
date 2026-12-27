#include <arpa/inet.h>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <fcntl.h>
#include <iostream>
#include <poll.h>
#include <stdexcept>
#include <termios.h>
#include <unistd.h>
#include <vector>
using namespace std;
using Clock = chrono::steady_clock;
using Bytes = vector<unsigned char>;
void require(bool ok, const char *why) {
  if (!ok)
    throw runtime_error(why);
}
uint16_t crc(const Bytes &b) {
  uint16_t v = 0xffff;
  for (auto c : b) {
    v ^= c;
    for (int i = 0; i < 8; i++)
      v = (v >> 1) ^ ((v & 1) ? 0xa001 : 0);
  }
  return v;
}
int word(const Bytes &b, int i) { return b.at(i) * 256 + b.at(i + 1); }
void append(Bytes &b, int n) {
  b.push_back(n >> 8);
  b.push_back(n & 255);
}
struct Bus {
  string address;
  int port;
  int fd = -1;
  Clock::time_point deadline{};
  void reset() {
    if (fd >= 0)
      close(fd);
    fd = -1;
  }
  ~Bus() { reset(); }
  void wait_for(short event) {
    int ms =
        chrono::duration_cast<chrono::milliseconds>(deadline - Clock::now())
            .count();
    pollfd p{fd, event, 0};
    require(ms > 0 && poll(&p, 1, ms) > 0, "timeout");
    require(p.revents & event, "disconnect");
  }
  void start() {
    if (fd >= 0)
      return;
    if (port) {
      sockaddr_in sa{};
      sa.sin_family = AF_INET;
      sa.sin_port = htons(port);
      require(inet_pton(AF_INET, address.c_str(), &sa.sin_addr) == 1, "IPv4");
      fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);
      require(fd >= 0, "socket");
      if (connect(fd, (sockaddr *)&sa, sizeof(sa)) < 0) {
        require(errno == EINPROGRESS, "connect");
        wait_for(POLLOUT);
        int error = 0;
        socklen_t size = sizeof(error);
        require(!getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &size) && !error,
                "offline");
      }
    } else {
      fd = open(address.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK);
      termios settings{};
      require(fd >= 0 && !tcgetattr(fd, &settings), "serial");
      cfmakeraw(&settings);
      settings.c_cflag |= CLOCAL | CREAD | CSTOPB;
      settings.c_cflag &= ~CRTSCTS;
      cfsetspeed(&settings, B19200);
      require(!tcsetattr(fd, TCSANOW, &settings), "termios");
    }
  }
  void transfer(Bytes &b, bool out) {
    size_t i = 0;
    while (i < b.size()) {
      wait_for(out ? POLLOUT : POLLIN);
      auto n =
          out ? write(fd, &b[i], b.size() - i) : read(fd, &b[i], b.size() - i);
      if (n < 0 && (errno == EINTR || errno == EAGAIN))
        continue;
      require(n > 0, "short-frame");
      i += n;
    }
  }
  Bytes get(int n) {
    Bytes b(n);
    transfer(b, false);
    return b;
  }
  // The MBAP length counts the unit plus the PDU. TCP has no frame boundaries.
  Bytes readRegisters(int tx, int unit, int function, int offset, int count) {
    require(unit >= 1 && unit <= 247 && (function == 3 || function == 4) &&
                count >= 1 && count <= 125 && offset >= 0 &&
                offset + count <= 65536,
            "register range");
    deadline = Clock::now() + chrono::milliseconds(750);
    start();
    Bytes q;
    if (port) {
      append(q, tx);
      append(q, 0);
      append(q, 6);
    }
    q.push_back(unit);
    q.push_back(function);
    append(q, offset);
    append(q, count);
    if (!port) {
      usleep(3000);
      tcflush(fd, TCIFLUSH);
      auto c = crc(q);
      q.push_back(c & 255);
      q.push_back(c >> 8);
    }
    transfer(q, true);
    int length = 0;
    if (port) {
      auto h = get(6);
      length = word(h, 4);
      require(word(h, 0) == tx && !word(h, 2) &&
                  (length == 3 || length == 3 + 2 * count),
              "MBAP mismatch");
    }
    auto b = get(3);
    bool error = b[1] == (function | 128);
    require(b[0] == unit && (error || b[1] == function),
            "unit/function mismatch");
    require(!port || length == (error ? 3 : 3 + 2 * count), "length mismatch");
    if (!error) {
      require(b[2] == 2 * count, "byte count");
      auto data = get(b[2]);
      b.insert(b.end(), data.begin(), data.end());
    }
    if (!port) {
      auto c = get(2);
      require(crc(b) == c[0] + 256 * c[1], "RTU CRC");
    }
    if (error)
      throw runtime_error("Modbus exception " + to_string(b[2]));
    return Bytes(b.begin() + 3, b.end());
  }
};
