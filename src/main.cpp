#include "modbus.hpp"
#include "radio.hpp"
#include <atomic>
#include <cstring>
#include <fstream>
#include <map>
#include <mutex>
#include <sys/file.h>
#include <sys/stat.h>
#include <thread>
volatile sig_atomic_t stop = 0;
void quit(int) { stop = 1; }
map<string, string> cfg;
string option(string k, string fallback = "") {
  auto it = cfg.find(k);
  return it == cfg.end() ? fallback : it->second;
}
int num(string k, int fallback) {
  return stoi(option(k, to_string(fallback)), nullptr, 0);
}
mutex loglock;
void logline(string line) {
  lock_guard<mutex> g(loglock);
  cerr << line << endl;
}
void pauseMs(int ms) {
  while (!stop && ms > 0) {
    this_thread::sleep_for(chrono::milliseconds(min(ms, 100)));
    ms -= 100;
  }
}
#include "outbox.hpp"
long long nowMs() {
  return chrono::duration_cast<chrono::milliseconds>(
             chrono::system_clock::now().time_since_epoch())
      .count();
}
void ingest(Store &db, string src, Bytes b) {
  require(b.size() == 8, "expected four words");
  // One integer schema across all buses. No host-endian casts.
  ostringstream x;
  x << "\"source\":\"" << src << "\",\"ts_ms\":" << nowMs()
    << ",\"seq\":" << word(b, 0) << ",\"voltage_dV\":" << word(b, 2)
    << ",\"current_mA\":" << word(b, 4) << ",\"power_W\":" << word(b, 6);
  db.push(x.str());
  if (num("verbose", 0))
    logline(x.str());
}
void meter(Store &db, string type) {
  Bus bus{cfg.at(type), type == "tcp" ? num("tcp_port", 1502) : 0};
  int unit = num(type + "_unit", 1), offset = num(type + "_offset", 0),
      fc = num(type + "_fc", 3);
  uint16_t tx = 0;
  while (!stop) {
    auto begin = Clock::now();
    auto b = bus.readRegisters(++tx, unit, fc, offset, 4);
    ingest(db, type, b);
    pauseMs(max(0, num("interval_ms", 1000) -
                       int(chrono::duration_cast<chrono::milliseconds>(
                               Clock::now() - begin)
                               .count())));
  }
}
void frames(Store &db, string type) {
  Handle h;
  Radio radio;
  auto path = cfg.at(type);
  bool sim = path.rfind("mock:", 0) == 0;
  if (sim) {
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(stoi(path.substr(5)));
    h.fd = socket(AF_INET, SOCK_DGRAM, 0);
    require(!bind(h.fd, (sockaddr *)&addr, sizeof(addr)), "mock bind");
  } else if (type == "can") {
    h.fd = socket(PF_CAN, SOCK_RAW, CAN_RAW);
    sockaddr_can a{};
    a.can_family = AF_CAN;
    a.can_ifindex = if_nametoindex(path.c_str());
    require(a.can_ifindex && !bind(h.fd, (sockaddr *)&a, sizeof(a)),
            "SocketCAN bind");
  } else
    radio.begin(path, num("lora_hz", 0));
  while (!stop) {
    Bytes b;
    if (!sim && type == "lora") {
      b = radio.next();
      if (b.empty())
        continue;
    } else {
      if (!ready(h.fd))
        continue;
      if (type == "can") {
        can_frame f{};
        auto n = recv(h.fd, &f, sizeof(f), MSG_TRUNC);
        if (n != sizeof(f) || f.can_id != unsigned(num("can_id", 0x321)) ||
            f.can_dlc != 8)
          continue;
        b.assign(f.data, f.data + 8);
      } else {
        b.resize(8);
        if (recv(h.fd, b.data(), 8, MSG_TRUNC) != 8)
          continue;
      }
    }
    ingest(db, type, b);
  }
}
int main(int argc, char **argv) {
  if (argc != 2) {
    cerr << "Usage: gateway FILE.conf\n";
    return 2;
  }
  try {
    ifstream file(argv[1]);
    require(file.good(), "config missing");
    for (string line; getline(file, line);) {
      if (!line.empty() && line.back() == '\r')
        line.pop_back();
      if (line.empty() || line[0] == '#')
        continue;
      auto pos = line.find('=');
      require(pos != string::npos, "bad config line");
      cfg[line.substr(0, pos)] = line.substr(pos + 1);
    }
    for (auto k : {"site", "db", "broker", "ca", "cert", "key", "topic"})
      require(!option(k).empty(), "missing mandatory setting");
    require(cfg.at("site").find_first_not_of(
                "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
                "_-") == string::npos,
            "bad site");
    require(num("interval_ms", 1000) >= 10, "interval too short");
    signal(SIGINT, quit);
    signal(SIGTERM, quit);
    signal(SIGPIPE, SIG_IGN);
    Handle lock;
    lock.fd = open((cfg.at("db") + ".lock").c_str(), O_RDWR | O_CREAT, 0600);
    require(lock.fd >= 0 && !flock(lock.fd, LOCK_EX | LOCK_NB),
            "database unavailable or already in use");
    Store db(cfg.at("db"));
    mqcheck(mosquitto_lib_init());
    vector<thread> workers;
    for (string kind : {"mqtt", "tcp", "rtu", "can", "lora"}) {
      if (kind == "mqtt" && num("offline", 0))
        continue;
      if (kind != "mqtt" && option(kind).empty())
        continue;
      workers.emplace_back([&, kind] {
        while (!stop) {
          try {
            if (kind == "mqtt")
              publish(db);
            else if (kind == "tcp" || kind == "rtu")
              meter(db, kind);
            else
              frames(db, kind);
          } catch (const exception &e) {
            logline(kind + ": " + e.what());
            pauseMs(1000);
          }
        }
      });
    }
    for (auto &t : workers)
      t.join();
    mosquitto_lib_cleanup();
  } catch (const exception &e) {
    cerr << e.what() << endl;
    return 1;
  }
}
