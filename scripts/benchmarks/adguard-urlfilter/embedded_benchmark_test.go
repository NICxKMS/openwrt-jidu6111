package urlfilter_test

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/AdguardTeam/urlfilter"
	"github.com/AdguardTeam/urlfilter/filterlist"
	"github.com/AdguardTeam/urlfilter/rules"
)

func TestEmbeddedBenchmark(t *testing.T) {
	dir := os.Getenv("EMBEDDED_CORPUS")
	if dir == "" {
		t.Skip("private benchmark fixture not selected")
	}
	open := func() (*filterlist.RuleStorage, *urlfilter.DNSEngine) {
		t.Helper()
		var ls []filterlist.Interface
		for i := 0; i < 6; i++ {
			f, err := filterlist.NewFile(&filterlist.FileConfig{Path: filepath.Join(dir, fmt.Sprintf("%d.txt", i)), ID: rules.ListID(1796400000 + i), IgnoreCosmetic: true})
			if err != nil {
				t.Fatal(err)
			}
			ls = append(ls, f)
		}
		st, err := filterlist.NewRuleStorage(ls)
		if err != nil {
			t.Fatal(err)
		}
		return st, urlfilter.NewDNSEngine(st)
	}
	snap := func() runtime.MemStats { var m runtime.MemStats; runtime.ReadMemStats(&m); return m }
	runtime.GC()
	before := snap()
	start := time.Now()
	st, e := open()
	build := time.Since(start)
	after := snap()
	runtime.GC()
	retained := snap()
	start = time.Now()
	for i := 0; i < 20000; i++ {
		k := (i * 17) % 356373
		sum := sha256.Sum256([]byte(fmt.Sprint(k)))
		host := fmt.Sprintf("%x.example.net", sum[:8])
		if i%2 == 0 {
			host = "sub." + host
		}
		if i%5 == 0 {
			host = "allowed." + host + ".invalid"
		}
		_, ok := e.Match(host)
		want := i%5 != 0
		if ok != want {
			t.Fatalf("match %s got %v want %v", host, ok, want)
		}
	}
	queries := time.Since(start)
	runtime.GC()
	warm := snap()
	start = time.Now()
	st2, e2 := open()
	rebuild := time.Since(start)
	runtime.GC()
	double := snap()
	// Validate decisions in a separate pass after collecting all performance
	// measurements, so hashing, sorting and formatting do not affect them.
	h := sha256.New()
	attribution := sha256.New()
	for i := 0; i < 20000; i++ {
		k := (i * 17) % 356373
		sum := sha256.Sum256([]byte(fmt.Sprint(k)))
		host := fmt.Sprintf("%x.example.net", sum[:8])
		if i%2 == 0 {
			host = "sub." + host
		}
		if i%5 == 0 {
			host = "allowed." + host + ".invalid"
		}
		r, ok := e.Match(host)
		want := i%5 != 0
		if ok != want {
			t.Fatalf("match %s got %v want %v", host, ok, want)
		}
		if ok {
			if r.NetworkRule == nil || r.NetworkRule.Whitelist {
				t.Fatalf("unexpected result for %s", host)
			}
			expectedText := fmt.Sprintf("||%x.example.net^", sum[:8])
			id := r.NetworkRule.GetFilterListID()
			if r.NetworkRule.Text() != expectedText || (id != rules.ListID(1796400000+k%6) && !(k < 80392 && id == rules.ListID(1796400000+(k+1)%6))) {
				t.Fatalf("unexpected selected rule or attribution for %s", host)
			}
			unique := map[string]bool{}
			for _, rule := range r.NetworkRules {
				unique[fmt.Sprintf("%d:%s", rule.GetFilterListID(), rule.Text())] = true
			}
			all := make([]string, 0, len(unique))
			for rule := range unique {
				all = append(all, rule)
			}
			sort.Strings(all)
			fmt.Fprintf(h, "%s %t %s %s\n", host, ok, expectedText, strings.Join(all, ";"))
			fmt.Fprintf(attribution, "%s %d %s\n", host, id, expectedText)
		} else {
			fmt.Fprintf(h, "%s %t\n", host, ok)
		}
	}
	runtime.KeepAlive(e)
	runtime.KeepAlive(e2)
	if err := st2.Close(); err != nil {
		t.Fatal(err)
	}
	if err := st.Close(); err != nil {
		t.Fatal(err)
	}
	fmt.Printf("METRICS build_ms=%d retained_bytes=%d build_alloc_bytes=%d queries_ms=%d warm_bytes=%d rebuild_ms=%d double_bytes=%d decision_digest=%x attribution_digest=%x\n", build.Milliseconds(), retained.HeapAlloc-before.HeapAlloc, after.TotalAlloc-before.TotalAlloc, queries.Milliseconds(), warm.HeapAlloc-before.HeapAlloc, rebuild.Milliseconds(), double.HeapAlloc-before.HeapAlloc, h.Sum(nil), attribution.Sum(nil))
}
