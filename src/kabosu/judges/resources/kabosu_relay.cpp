// kabosu relay: runs kabosu communication problems on DOMjudge as an
// interactive multi-pass output validator (problem.yaml:
// "type: pass-fail interactive multi-pass", limits.validation_passes: 2).
//
// DOMjudge ABI: run IN ANSWER FEEDBACK_DIR; stdin = team stdout,
// stdout = team stdin; exit 42 = accept, 43 = reject, other = judge error.
// Pass 2 gets FEEDBACK_DIR/nextpass.in as IN; other feedback files persist.
//
// Configuration: relay.conf next to this program (key=value lines).
//
// mode=multi-process (yukicoder-style manager: FD 0/1 = process 1,
//   FD 3/4 = process 2, argv INPUT ANSWER SOURCE SCORE_FILE, exit 0 = AC)
//   pass 1: the team program is process 1 and talks live to the manager.
//           The pass ends when process 1 closes its output.
//   pass 2: a fresh manager gets process 1's recorded output replayed
//           (its messages to process 1 must repeat the recorded ones, and it
//           must send nothing more to process 1) and the team program is
//           process 2, live.
//   This requires a deterministic manager and process 1's session to be
//   complete before the manager needs anything from process 2.
//
// mode=run-twice (kabosu-run-twice-v1 / Polygon runTwice)
//   pass 1: run 1 (batch: the relay feeds the input and records the output;
//           interactive: the interactor talks to the team program), then the
//           transformer (or identity) writes nextpass.in.
//   pass 2: run 2 and the final check against the original input/answer.

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace {

const int ACCEPT = 42, REJECT = 43, JUDGE_ERROR = 1;
std::string g_dir, g_fb;
std::map<std::string, std::string> g_conf;

void note(const std::string& msg) {
    std::ofstream(g_fb + "/judgemessage.txt", std::ios::app) << msg << '\n';
}

[[noreturn]] void finish(int code, const std::string& msg = "") {
    if (!msg.empty()) note(msg);
    std::exit(code);
}

std::string read_file(const std::string& path) {
    std::ifstream f(path, std::ios::binary);
    std::stringstream ss;
    ss << f.rdbuf();
    return ss.str();
}

void write_file(const std::string& path, const std::string& data) {
    std::ofstream(path, std::ios::binary) << data;
}

bool exists(const std::string& path) {
    struct stat st;
    return stat(path.c_str(), &st) == 0;
}

std::vector<std::string> split(const std::string& s) {
    std::istringstream in(s);
    std::vector<std::string> out;
    std::string w;
    while (in >> w) out.push_back(w);
    return out;
}

std::vector<std::string> program(const std::string& key) {
    auto it = g_conf.find(key);
    if (it == g_conf.end()) finish(JUDGE_ERROR, "relay.conf: missing " + key);
    std::vector<std::string> argv = split(it->second);
    if (!argv.empty() && argv[0].rfind("./", 0) == 0) argv[0] = g_dir + argv[0].substr(1);
    return argv;
}

// Start argv with the given fd mapping (target fd -> source fd); others closed.
pid_t spawn(const std::vector<std::string>& argv, const std::map<int, int>& fds) {
    pid_t pid = fork();
    if (pid < 0) finish(JUDGE_ERROR, "fork failed");
    if (pid == 0) {
        std::map<int, int> high;
        for (auto& [target, src] : fds) high[target] = fcntl(src, F_DUPFD, 64);
        for (auto& [target, src] : high) dup2(src, target);
        for (int fd = 0; fd < 1024; ++fd)
            if (!high.count(fd) && fd != 2) close(fd);
        if (!high.count(2)) {
            int err = open((g_fb + "/relay_child.stderr").c_str(),
                           O_WRONLY | O_CREAT | O_APPEND, 0644);
            if (err >= 0) dup2(err, 2);
        }
        std::vector<char*> args;
        for (auto& a : argv) args.push_back(const_cast<char*>(a.c_str()));
        args.push_back(nullptr);
        execv(args[0], args.data());
        _exit(127);
    }
    return pid;
}

int wait_status(pid_t pid) {
    int st = 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    return st;
}

int map_testlib(int st) {
    if (!WIFEXITED(st)) return JUDGE_ERROR;
    int c = WEXITSTATUS(st);
    if (c == 0 || c == 7) return ACCEPT;
    if (c == 1 || c == 2 || c == 4 || c == 8) return REJECT;
    return JUDGE_ERROR;
}

int map_domjudge(int st) {
    if (!WIFEXITED(st)) return JUDGE_ERROR;
    int c = WEXITSTATUS(st);
    return c == 42 ? ACCEPT : c == 43 ? REJECT : JUDGE_ERROR;
}

// Feed `input` to the team (stdout) and record its output (stdin) until EOF,
// without deadlocking when both directions are large.
std::string batch_session(const std::string& input) {
    std::string out;
    size_t sent = 0;
    bool in_open = true, out_open = true;
    fcntl(1, F_SETFL, fcntl(1, F_GETFL) | O_NONBLOCK);
    if (input.empty()) { close(1); out_open = false; }
    char buf[65536];
    while (in_open) {
        pollfd p[2];
        int n = 0;
        p[n++] = {0, POLLIN, 0};
        if (out_open) p[n++] = {1, POLLOUT, 0};
        if (poll(p, n, -1) < 0) { if (errno == EINTR) continue; break; }
        if (p[0].revents) {
            ssize_t r = read(0, buf, sizeof buf);
            if (r <= 0) in_open = false; else out.append(buf, r);
        }
        if (out_open && n > 1 && p[1].revents) {
            if (p[1].revents & (POLLERR | POLLHUP)) { close(1); out_open = false; continue; }
            ssize_t w = write(1, input.data() + sent, input.size() - sent);
            if (w > 0) sent += w;
            if (w < 0 && errno != EAGAIN) { close(1); out_open = false; }
            if (sent == input.size() && out_open) { close(1); out_open = false; }
        }
    }
    return out;
}

// ---------------------------------------------------------------- run-twice

int run_interactor(const std::string& in, const std::string& ans, const std::string& out_file) {
    std::string proto = g_conf["interactor_protocol"];
    std::vector<std::string> argv = program("interactor");
    std::string sub = g_fb + "/kabosu_interactor_feedback";
    mkdir(sub.c_str(), 0755);
    if (proto == "testlib-interactor") {
        argv.insert(argv.end(), {in, out_file, ans});
    } else {
        argv.insert(argv.end(), {in, ans, sub});
    }
    pid_t pid = spawn(argv, {{0, 0}, {1, 1}});
    close(0);
    close(1);
    int st = wait_status(pid);
    if (proto == "domjudge-validator-v9" && exists(sub + "/interactor.out"))
        write_file(out_file, read_file(sub + "/interactor.out"));
    if (!exists(out_file)) write_file(out_file, "");
    return proto == "testlib-interactor" ? map_testlib(st) : map_domjudge(st);
}

bool tokens_equal(const std::string& a, const std::string& b, bool fl, double aeps,
                  double reps) {
    std::vector<std::string> x = split(a), y = split(b);
    if (x.size() != y.size()) return false;
    for (size_t i = 0; i < x.size(); ++i) {
        if (x[i] == y[i]) continue;
        if (!fl) return false;
        char *e1, *e2;
        double u = std::strtod(x[i].c_str(), &e1), v = std::strtod(y[i].c_str(), &e2);
        if (*e1 || *e2 || !std::isfinite(u) || !std::isfinite(v)) return false;
        if (std::fabs(u - v) > aeps && std::fabs(u - v) > reps * std::fabs(v)) return false;
    }
    return true;
}

int final_check(const std::string& orig_in, const std::string& out, const std::string& ans) {
    std::string cmp = g_conf["comparison"];
    if (cmp == "checker") {
        std::string proto = g_conf["checker_protocol"];
        std::vector<std::string> argv = program("checker");
        if (proto == "testlib-checker") {
            argv.insert(argv.end(), {orig_in, out, ans});
            int devnull = open("/dev/null", O_RDWR);
            int st = wait_status(spawn(argv, {{0, devnull}, {1, devnull}}));
            return map_testlib(st);
        }
        std::string sub = g_fb + "/kabosu_checker_feedback";
        mkdir(sub.c_str(), 0755);
        argv.insert(argv.end(), {orig_in, ans, sub});
        int in = open(out.c_str(), O_RDONLY);
        int devnull = open("/dev/null", O_RDWR);
        return map_domjudge(wait_status(spawn(argv, {{0, in}, {1, devnull}})));
    }
    std::string o = read_file(out), a = read_file(ans);
    bool ok;
    if (cmp == "exact") ok = o == a;
    else if (cmp == "float")
        ok = tokens_equal(o, a, true, std::atof(g_conf["abs_eps"].c_str()),
                          std::atof(g_conf["rel_eps"].c_str()));
    else ok = tokens_equal(o, a, false, 0, 0);  // tokens, lines
    return ok ? ACCEPT : REJECT;
}

int run_twice(const std::string& in, const std::string& ans) {
    std::string orig = g_fb + "/kabosu_original.in";
    bool second = exists(g_fb + "/kabosu_state");
    std::string kind = g_conf[second ? "second_run" : "first_run"];
    std::string out = g_fb + (second ? "/kabosu_run2.out" : "/kabosu_run1.out");
    if (!second) write_file(orig, read_file(in));
    int verdict;
    if (kind == "interactive") {
        verdict = run_interactor(in, ans, out);
    } else {
        write_file(out, batch_session(read_file(in)));
        verdict = ACCEPT;
    }
    if (verdict != ACCEPT) return verdict;
    if (second) {
        if (kind == "interactive") return ACCEPT;
        return final_check(orig, out, ans);
    }
    std::string next = g_fb + "/nextpass.in";
    if (g_conf.count("transformer")) {
        std::vector<std::string> argv = program("transformer");
        argv.insert(argv.end(), {orig, out, next});
        int devnull = open("/dev/null", O_RDWR);
        int st = wait_status(spawn(argv, {{0, devnull}, {1, devnull}}));
        if (!WIFEXITED(st)) return JUDGE_ERROR;
        if (WEXITSTATUS(st) != 0) return REJECT;
        if (!exists(next)) finish(JUDGE_ERROR, "transformer wrote no input");
    } else {
        write_file(next, read_file(out));
    }
    write_file(g_fb + "/kabosu_state", "run2\n");
    return ACCEPT;
}

// ------------------------------------------------------------ multi-process

int manager_verdict(int st) {
    if (!WIFEXITED(st)) return JUDGE_ERROR;
    return WEXITSTATUS(st) == 0 ? ACCEPT : REJECT;
}

int multi_process(const std::string& in, const std::string& ans) {
    std::string orig = g_fb + "/kabosu_original.in";
    bool second = exists(g_fb + "/kabosu_state");
    if (!second) write_file(orig, read_file(in));
    std::vector<std::string> argv = program("manager");
    argv.insert(argv.end(), {orig, ans, "", g_fb + "/kabosu_score.txt"});
    int a[2], b[2], c[2], d[2];  // a: ->FD0, b: FD1->, c: ->FD3, d: FD4->
    if (pipe(a) || pipe(b) || pipe(c) || pipe(d)) finish(JUDGE_ERROR, "pipe failed");
    int err = open((g_fb + (second ? "/manager2.stderr" : "/manager1.stderr")).c_str(),
                   O_WRONLY | O_CREAT | O_TRUNC, 0644);
    pid_t pid = spawn(argv, {{0, a[0]}, {1, b[1]}, {2, err}, {3, c[0]}, {4, d[1]}});
    close(a[0]); close(b[1]); close(c[0]); close(d[1]); close(err);
    signal(SIGPIPE, SIG_IGN);
    std::string p1_out_path = g_fb + "/kabosu_p1_output", p1_in_path = g_fb + "/kabosu_p1_input";
    char buf[65536];
    if (!second) {
        // Live process 1 on our stdin/stdout; process 2 channel stays silent.
        std::string to_p1, from_p1;
        bool team_open = true, mgr_open = true, p2_open = true;
        while (team_open) {
            pollfd p[3] = {{0, POLLIN, 0}, {mgr_open ? b[0] : -1, POLLIN, 0},
                           {p2_open ? d[0] : -1, POLLIN, 0}};
            if (poll(p, 3, -1) < 0) { if (errno == EINTR) continue; break; }
            if (p[0].revents) {
                ssize_t r = read(0, buf, sizeof buf);
                if (r <= 0) team_open = false;
                else { from_p1.append(buf, r); if (write(a[1], buf, r) < 0) {} }
            }
            if (mgr_open && p[1].revents) {
                ssize_t r = read(b[0], buf, sizeof buf);
                if (r <= 0) mgr_open = false;
                else { to_p1.append(buf, r); if (write(1, buf, r) < 0) {} }
            }
            if (p2_open && p[2].revents) {
                ssize_t r = read(d[0], buf, sizeof buf);
                if (r <= 0) p2_open = false;
            }
            int st;
            if (waitpid(pid, &st, WNOHANG) == pid) {
                write_file(p1_out_path, from_p1);
                return manager_verdict(st);  // decided without process 2
            }
        }
        close(a[1]);
        close(1);
        usleep(200000);
        int st;
        if (waitpid(pid, &st, WNOHANG) == pid) return manager_verdict(st);
        kill(pid, SIGKILL);
        wait_status(pid);
        write_file(p1_out_path, from_p1);
        write_file(p1_in_path, to_p1);
        write_file(g_fb + "/nextpass.in", read_file(orig));
        write_file(g_fb + "/kabosu_state", "process2\n");
        return ACCEPT;
    }
    // Pass 2: replay process 1, live process 2 on our stdin/stdout.
    std::string replay = read_file(p1_out_path), expect = read_file(p1_in_path), got;
    size_t sent = 0;
    fcntl(a[1], F_SETFL, fcntl(a[1], F_GETFL) | O_NONBLOCK);
    if (replay.empty()) { close(a[1]); a[1] = -1; }
    bool team_open = true, to_p1_open = true, to_p2_open = true;
    for (;;) {
        pollfd p[4] = {{team_open ? 0 : -1, POLLIN, 0}, {to_p1_open ? b[0] : -1, POLLIN, 0},
                       {to_p2_open ? d[0] : -1, POLLIN, 0}, {a[1], POLLOUT, 0}};
        if (poll(p, 4, 100) < 0 && errno != EINTR) break;
        if (team_open && p[0].revents) {
            ssize_t r = read(0, buf, sizeof buf);
            if (r <= 0) { team_open = false; close(c[1]); c[1] = -1; }
            else if (write(c[1], buf, r) < 0) {}
        }
        if (to_p1_open && p[1].revents) {
            ssize_t r = read(b[0], buf, sizeof buf);
            if (r <= 0) to_p1_open = false;
            if (r > 0) {
                got.append(buf, r);
                size_t n = std::min(got.size(), expect.size());
                if (got.size() > expect.size() || got.compare(0, n, expect, 0, n) != 0) {
                    kill(pid, SIGKILL);
                    wait_status(pid);
                    finish(JUDGE_ERROR, "manager sent different data to process 1 on replay: "
                                        "it is not deterministic, or the protocol is not "
                                        "sequential (process 1 needed after process 2 started)");
                }
            }
        }
        if (to_p2_open && p[2].revents) {
            ssize_t r = read(d[0], buf, sizeof buf);
            if (r <= 0) to_p2_open = false;
            else if (write(1, buf, r) < 0) {}
        }
        if (a[1] >= 0 && p[3].revents) {
            ssize_t w = write(a[1], replay.data() + sent, replay.size() - sent);
            if (w > 0) sent += w;
            if (sent == replay.size() || (w < 0 && errno != EAGAIN)) { close(a[1]); a[1] = -1; }
        }
        int st;
        if (waitpid(pid, &st, WNOHANG) == pid) {
            close(1);
            unlink((g_fb + "/nextpass.in").c_str());
            return manager_verdict(st);
        }
    }
    return JUDGE_ERROR;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 4) return JUDGE_ERROR;
    std::string self = argv[0];
    g_dir = self.substr(0, self.find_last_of('/'));
    g_fb = argv[3];
    std::ifstream conf(g_dir + "/relay.conf");
    std::string line;
    while (std::getline(conf, line)) {
        size_t eq = line.find('=');
        if (eq != std::string::npos && line[0] != '#')
            g_conf[line.substr(0, eq)] = line.substr(eq + 1);
    }
    std::string mode = g_conf["mode"];
    int verdict;
    if (mode == "run-twice") verdict = run_twice(argv[1], argv[2]);
    else if (mode == "multi-process") verdict = multi_process(argv[1], argv[2]);
    else finish(JUDGE_ERROR, "relay.conf: unknown mode " + mode);
    return verdict;
}
