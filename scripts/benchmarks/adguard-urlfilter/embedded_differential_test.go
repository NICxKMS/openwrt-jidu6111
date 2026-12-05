package urlfilter_test

import (
	"fmt"
	"sort"
	"strings"
	"testing"

	"github.com/AdguardTeam/urlfilter"
	"github.com/AdguardTeam/urlfilter/filterlist"
	"github.com/AdguardTeam/urlfilter/rules"
	"github.com/miekg/dns"
)

func TestEmbeddedDifferential(t *testing.T) {
	t.Run("overlap", func(t *testing.T) { embeddedDifferential(t, true) })
	t.Run("unmasked", func(t *testing.T) { embeddedDifferential(t, false) })
}

func embeddedDifferential(t *testing.T, overlap bool) {
	t.Helper()
	lists := []string{
		"||example.org^\n||a.com^\n||exception.example^\n@@||allow.exception.example^\n||important.example^$important\n||bad.example^\n||bad.example^$badfilter\n||rewrite.example^$dnsrewrite=127.0.0.1\n||type.example^$dnstype=A\n||case.example^$match-case\n||overlap.example^\n||example^\n/^regex[0-9]+\\.example$/\n0.0.0.0 host.example host2.example\n::1 host.example\n||xn--bcher-kva.example^\n||wild*.example^\n||same.example^\n||a.example^\n||tie-one.test/*\n||tie-one.test^\n||tie-two.test^\n||tie-two.test/*\n",
		"@@||important.example^\n||overlap.example^$dnstype=A\n||same.example^\n||a.example^\n@@||allow.exception.example^\n0.0.0.0 host.example # comment\n||unicode.example^\n||mixed.example^\n",
		"||example.org^\n@@||sub.example.org^\n||mixed.example^$important\n@@||rewrite.example^$dnsrewrite=127.0.0.1\n127.0.0.2 host.example\n",
	}
	if !overlap {
		lists[0] = strings.ReplaceAll(lists[0], "||example^\n", "")
	}
	var ls []filterlist.Interface
	for i, s := range lists {
		ls = append(ls, filterlist.NewBytes(&filterlist.BytesConfig{ID: rules.ListID(4294967296 + i), RulesText: []byte(s), IgnoreCosmetic: true}))
	}
	st, err := filterlist.NewRuleStorage(ls)
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	e := urlfilter.NewDNSEngine(st)
	hosts := []string{"example.org", "sub.example.org", "a.com", "not-a.com", "exception.example", "allow.exception.example", "important.example", "bad.example", "rewrite.example", "type.example", "CASE.example", "case.example", "Case.Example", "overlap.example", "deep.overlap.example", "regex42.example", "host.example", "host2.example", "HOST.example", "xn--bcher-kva.example", "wild123.example", "same.example", "a.example", "a.example.", "mixed.example", "unicode.example", "notexample.org", "tie-one.test", "tie-two.test"}
	for _, host := range hosts {
		for _, typ := range []uint16{dns.TypeA, dns.TypeAAAA} {
			r, ok := e.MatchRequest(&urlfilter.DNSRequest{Hostname: host, DNSType: typ})
			selected := "-"
			var all []string
			if r != nil {
				if r.NetworkRule != nil {
					selected = fmt.Sprintf("%d:%s", r.NetworkRule.GetFilterListID(), r.NetworkRule.Text())
				}
				unique := map[string]bool{}
				for _, nr := range r.NetworkRules {
					unique[fmt.Sprintf("net:%d:%s", nr.GetFilterListID(), nr.Text())] = true
				}
				for _, hr := range r.HostRulesV4 {
					unique[fmt.Sprintf("v4:%d:%s", hr.GetFilterListID(), hr.Text())] = true
				}
				for _, hr := range r.HostRulesV6 {
					unique[fmt.Sprintf("v6:%d:%s", hr.GetFilterListID(), hr.Text())] = true
				}
				for _, nr := range r.DNSRewrites() {
					unique[fmt.Sprintf("rewrite:%d:%s", nr.GetFilterListID(), nr.Text())] = true
				}
				for s := range unique {
					all = append(all, s)
				}
				sort.Strings(all)
			}
			fmt.Printf("DECISION %t %s %d %t %s %s\n", overlap, host, typ, ok, selected, strings.Join(all, ";"))
		}
	}
}
