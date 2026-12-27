#include <memory>
#include <mosquitto.h>
#include <mutex>
#include <sqlite3.h>
#include <sstream>
struct Store {
  sqlite3 *db = nullptr;
  mutex lock;
  void check(int rc) {
    if (rc != SQLITE_OK)
      throw runtime_error(sqlite3_errmsg(db));
  }
  void exec(const char *sql) {
    check(sqlite3_exec(db, sql, nullptr, nullptr, nullptr));
  }
  Store(string path) {
    check(sqlite3_open(path.c_str(), &db));
    sqlite3_busy_timeout(db, 3000);
    exec("PRAGMA journal_mode=WAL;PRAGMA synchronous=FULL;"
         "CREATE TABLE IF NOT EXISTS queue(id INTEGER PRIMARY KEY "
         "AUTOINCREMENT, body TEXT NOT NULL);");
  }
  ~Store() { sqlite3_close(db); }
  void push(string body) {
    lock_guard<mutex> g(lock);
    sqlite3_stmt *s = nullptr;
    check(sqlite3_prepare_v2(db, "INSERT INTO queue(body) VALUES(?)", -1, &s,
                             nullptr));
    unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> cleanup(
        s, sqlite3_finalize);
    check(sqlite3_bind_text(s, 1, body.c_str(), -1, SQLITE_TRANSIENT));
    if (sqlite3_step(s) != SQLITE_DONE)
      throw runtime_error(sqlite3_errmsg(db));
  }
  pair<long long, string> first() {
    lock_guard<mutex> g(lock);
    sqlite3_stmt *s = nullptr;
    check(sqlite3_prepare_v2(
        db, "SELECT id,body FROM queue ORDER BY id LIMIT 1", -1, &s, nullptr));
    unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> cleanup(
        s, sqlite3_finalize);
    auto rc = sqlite3_step(s);
    if (rc == SQLITE_DONE)
      return {};
    require(rc == SQLITE_ROW, "queue read");
    return {sqlite3_column_int64(s, 0),
            reinterpret_cast<const char *>(sqlite3_column_text(s, 1))};
  }
  void ack(long long id) {
    lock_guard<mutex> g(lock);
    exec(("DELETE FROM queue WHERE id=" + to_string(id)).c_str());
  }
};
struct Session {
  bool connected = false;
  int confirmed = -1;
  static void connectCb(mosquitto *, void *ctx, int rc) {
    static_cast<Session *>(ctx)->connected = rc == 0;
  }
  static void ackCb(mosquitto *, void *ctx, int mid) {
    static_cast<Session *>(ctx)->confirmed = mid;
  }
};
void mqcheck(int rc) {
  if (rc)
    throw runtime_error(mosquitto_strerror(rc));
}
void publish(Store &db) {
  Session s;
  unique_ptr<mosquitto, decltype(&mosquitto_destroy)> m(
      mosquitto_new(cfg.at("site").c_str(), true, &s), mosquitto_destroy);
  auto c = m.get();
  require(c, "mqtt allocation");
  mosquitto_connect_callback_set(c, Session::connectCb);
  mosquitto_publish_callback_set(c, Session::ackCb);
  mqcheck(mosquitto_tls_set(c, cfg.at("ca").c_str(), nullptr,
                            cfg.at("cert").c_str(), cfg.at("key").c_str(),
                            nullptr));
  mqcheck(mosquitto_tls_insecure_set(c, false));
  mqcheck(mosquitto_connect(c, cfg.at("broker").c_str(), num("mqtt_port", 8883),
                            30));
  auto waitUntil = [&](auto done) {
    auto end = Clock::now() + chrono::seconds(8);
    while (!stop && !done()) {
      require(Clock::now() < end, "mqtt timeout");
      mqcheck(mosquitto_loop(c, 100, 1));
    }
  };
  waitUntil([&] { return s.connected; });
  if (!stop)
    logline("mqtt connected");
  while (!stop) {
    auto [id, body] = db.first();
    if (!id) {
      mqcheck(mosquitto_loop(c, 40, 1));
      continue;
    }
    int mid = 0;
    s.confirmed = -1;
    string data = "{\"id\":\"" + cfg.at("site") + "-" + to_string(id) + "\"," +
                  body + "}";
    mqcheck(mosquitto_publish(c, &mid, cfg.at("topic").c_str(), data.size(),
                              data.data(), 1, false));
    waitUntil([&] { return s.confirmed == mid; });
    if (s.confirmed == mid)
      db.ack(id);
  }
  mosquitto_disconnect(c);
}
