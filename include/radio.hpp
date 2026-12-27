#include <linux/can.h>
#include <linux/can/raw.h>
#include <linux/spi/spidev.h>
#include <net/if.h>
#include <sys/ioctl.h>
#include <sys/un.h>
struct Handle {
  int fd = -1;
  ~Handle() {
    if (fd >= 0)
      close(fd);
  }
  Handle() = default;
  Handle(const Handle &) = delete;
};
bool ready(int fd) {
  pollfd p{fd, POLLIN, 0};
  int n = poll(&p, 1, 250);
  require(n >= 0 && !(p.revents & (POLLHUP | POLLERR | POLLNVAL)),
          "input offline");
  return n > 0;
}
// SX1276, high band, explicit header, 125 kHz BW, SF7, CR 4/5, CRC on.
struct Radio {
  Handle h;
  uint8_t reg(uint8_t addr, int value = -1) {
    uint8_t tx[2] = {uint8_t(addr | (value < 0 ? 0 : 128)), uint8_t(value)},
            rx[2]{};
    spi_ioc_transfer x{};
    x.tx_buf = (uintptr_t)tx;
    x.rx_buf = (uintptr_t)rx;
    x.len = 2;
    x.speed_hz = 1000000;
    x.bits_per_word = 8;
    require(ioctl(h.fd, SPI_IOC_MESSAGE(1), &x) == 2, "SPI transfer");
    return rx[1];
  }
  void begin(string path, int hz) {
    require(hz >= 862000000 && hz <= 928000000, "set high-band LoRa frequency");
    h.fd = open(path.c_str(), O_RDWR);
    uint8_t mode = 0;
    require(h.fd >= 0 && !ioctl(h.fd, SPI_IOC_WR_MODE, &mode) &&
                reg(0x42) == 0x12,
            "SX1276 probe");
    reg(1, 0);
    usleep(2000);
    reg(1, 0x80);
    usleep(2000);
    reg(1, 0x81);
    auto frf = (uint64_t(hz) << 19) / 32000000;
    reg(6, frf >> 16);
    reg(7, (frf >> 8) & 255);
    reg(8, frf & 255);
    reg(0xf, 0);
    reg(0x1d, 0x72);
    reg(0x1e, 0x74);
    reg(0x26, 4);
    reg(0x20, 0);
    reg(0x21, 8);
    reg(0x39, 0x12);
    reg(0x12, 255);
    reg(1, 0x85);
  }
  Bytes next() {
    uint8_t f = reg(0x12);
    if (!(f & 64)) {
      usleep(5000);
      return {};
    }
    reg(0x12, f);
    require(!(f & 32) && (reg(0x1c) & 0x40), "radio CRC");
    require(reg(0x13) == 8, "radio length");
    reg(0xd, reg(0x10));
    Bytes data(8);
    for (auto &v : data)
      v = reg(0);
    return data;
  }
};
