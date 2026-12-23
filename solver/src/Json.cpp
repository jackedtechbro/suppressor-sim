#include "Json.H"
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace {
struct Parser {
    std::string s;
    std::size_t i = 0;

    [[noreturn]] void fail (char const* what) const {
        throw std::runtime_error(std::string("JSON: ") + what + " at offset " + std::to_string(i));
    }
    void ws () { while (i < s.size() && std::isspace(static_cast<unsigned char>(s[i]))) { ++i; } }
    void expect (char c) { ws(); if (i >= s.size() || s[i] != c) { fail("unexpected character"); } ++i; }
    bool accept (char c) { ws(); if (i < s.size() && s[i] == c) { ++i; return true; } return false; }

    std::string string () {
        expect('"');
        std::string out;
        while (i < s.size() && s[i] != '"') {
            if (s[i] == '\\' && i + 1 < s.size()) {
                ++i;
                if (s[i] == 'u') { i += 4; out += '?'; }
                else { out += s[i] == 'n' ? '\n' : s[i] == 't' ? '\t' : s[i]; }
            } else { out += s[i]; }
            ++i;
        }
        expect('"');
        return out;
    }
    Json value () {
        ws();
        if (i >= s.size()) { fail("unexpected end"); }
        Json j;
        const char c = s[i];
        if (c == '{') {
            j.type = Json::Object; ++i;
            if (accept('}')) { return j; }
            do { ws(); std::string k = string(); expect(':'); j.obj[k] = value(); } while (accept(','));
            expect('}');
        } else if (c == '[') {
            j.type = Json::Array; ++i;
            if (accept(']')) { return j; }
            do { j.arr.push_back(value()); } while (accept(','));
            expect(']');
        } else if (c == '"') {
            j.type = Json::String; j.str = string();
        } else if (!s.compare(i, 4, "true")) { j.type = Json::Bool; j.boolean = true; i += 4;
        } else if (!s.compare(i, 5, "false")) { j.type = Json::Bool; i += 5;
        } else if (!s.compare(i, 4, "null")) { i += 4;
        } else {
            char* end = nullptr;
            j.type = Json::Number;
            j.number = std::strtod(s.c_str() + i, &end);
            if (end == s.c_str() + i) { fail("bad value"); }
            i = static_cast<std::size_t>(end - s.c_str());
        }
        return j;
    }
};
}

Json Json::parse_file (std::string const& path)
{
    std::ifstream f(path);
    if (!f) { throw std::runtime_error("cannot open " + path); }
    std::stringstream ss;
    ss << f.rdbuf();
    Parser p{ss.str()};
    Json j = p.value();
    p.ws();
    if (p.i != p.s.size()) { p.fail("trailing data"); }
    return j;
}

Json const& Json::operator[] (std::string const& key) const
{
    auto it = obj.find(key);
    if (type != Object || it == obj.end()) { throw std::runtime_error("JSON: missing field " + key); }
    return it->second;
}

double Json::num () const
{
    if (type != Number) { throw std::runtime_error("JSON: expected a number"); }
    return number;
}

std::vector<double> Json::nums () const
{
    if (type != Array) { throw std::runtime_error("JSON: expected an array"); }
    std::vector<double> v;
    for (auto const& e : arr) { v.push_back(e.num()); }
    return v;
}
