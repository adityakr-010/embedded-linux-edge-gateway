// Standalone Modbus TCP starter device for the two-terminal WSL lesson.
#include <arpa/inet.h>
#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <unistd.h>
#include <vector>
using Bytes = std::vector<unsigned char>;
int word(const Bytes &b, int i) { return b[i] * 256 + b[i + 1]; }
void put(Bytes &b, uint16_t n) {
  b.push_back(n >> 8);
  b.push_back(n & 255);
}
bool transfer(int fd, Bytes &b, bool out) {
  size_t i = 0;
  while (i < b.size()) {
    ssize_t n = out ? send(fd, b.data() + i, b.size() - i, MSG_NOSIGNAL)
                    : recv(fd, b.data() + i, b.size() - i, 0);
    if (n < 0 && errno == EINTR)
      continue;
    if (n <= 0)
      return false;
    i += n;
  }
  for (auto v : b)
    printf("%02X ", v);
  puts("");
  fflush(stdout);
  return true;
}
int main() {
  int s = socket(AF_INET, SOCK_STREAM, 0);
  int one = 1;
  setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(1502);
  a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  if (bind(s, (sockaddr *)&a, sizeof(a)) || listen(s, 4)) {
    perror("listen");
    return 1;
  }
  std::cout << "Training meter 127.0.0.1:1502 | unit 1" << std::endl;
  uint16_t sequence = 0;
  for (;;) {
    int fd = accept(s, nullptr, nullptr);
    if (fd < 0)
      return 1;
    timeval timeout{10, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    while (true) {
      Bytes h(7);
      if (!transfer(fd, h, false) || word(h, 2) || word(h, 4) < 2 ||
          word(h, 4) > 254)
        break;
      Bytes p(word(h, 4) - 1);
      if (!transfer(fd, p, false))
        break;
      Bytes result;
      int error = 0;
      if (h[6] != 1)
        error = 11;
      else if (p[0] != 3 && p[0] != 4)
        error = 1;
      else if (p.size() != 5 || word(p, 3) < 1 || word(p, 3) > 125)
        error = 3;
      else if (word(p, 1) + word(p, 3) > 4)
        error = 2;
      else {
        uint16_t data[] = {++sequence, 2300, 1000, 230};
        result = {p[0], uint8_t(2 * word(p, 3))};
        for (int i = 0; i < word(p, 3); ++i)
          put(result, data[word(p, 1) + i]);
      }
      if (error)
        result = {uint8_t(p[0] | 0x80), uint8_t(error)};
      h[5] = 1 + result.size();
      h.insert(h.end(), result.begin(), result.end());
      if (!transfer(fd, h, true))
        break;
    }
    close(fd);
  }
}
