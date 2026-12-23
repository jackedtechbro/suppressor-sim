#pragma once
#include <map>
#include <string>
#include <vector>

// Just enough JSON to read handoff.json.
struct Json {
    enum Type { Null, Bool, Number, String, Array, Object } type = Null;
    bool boolean = false;
    double number = 0;
    std::string str;
    std::vector<Json> arr;
    std::map<std::string, Json> obj;

    static Json parse_file (std::string const& path);
    Json const& operator[] (std::string const& key) const;
    double num () const;
    std::vector<double> nums () const;
};
