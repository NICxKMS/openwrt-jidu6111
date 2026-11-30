/* Host-side fake cgroup syscalls; never touches actual cgroups. */

#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <stdio.h>
#include <string.h>
#include <sys/statfs.h>
#include <unistd.h>
#define CGROUP_BASEDIR "/sys/fs/cgroup/services"
static int marker, badfs, badmkdir, stat_error, open_error, fail_at, short_at, opens, writes, closes;
static char paths[3][256];
static int test_access(const char *p,int m) {
    assert(!strcmp(p,"/etc/jidu6111-service-memory-accounting") && m==F_OK);
    return marker?0:-1;
}
static int test_statfs(const char *p, struct statfs *fs) {
    assert(!strcmp(p,"/sys/fs/cgroup"));
    if (stat_error) { errno=EACCES; return -1; }
    fs->f_type=badfs?0:CGROUP2_SUPER_MAGIC;return 0;
}
static int mkdir_p(char *p,int m) {
    assert(!strcmp(p,CGROUP_BASEDIR "/dnsmasq") && m==0700);
    return badmkdir;
}
static int test_open(const char *p,int f) {
    assert(f==(O_WRONLY|O_CLOEXEC) && opens<3);
    if (open_error == opens + 1) { errno=EROFS; return -1; }
    strcpy(paths[opens],p);opens++;return opens;
}
static ssize_t test_write(int fd,const void *b,size_t n) {
    assert(fd==opens && n==7 && !memcmp(b,"+memory",7));writes++;
    if(writes==fail_at){errno=EBUSY;return -1;}
    if(writes==short_at)return 3;
    return n;
}
static int test_close(int fd){assert(fd==opens);closes++;return 0;}
#define access test_access
#define statfs(path, fs) test_statfs(path,fs)
#define open test_open
#define write test_write
#define close test_close
#include "procd_memory_helpers.h"

static void reset(void){marker=1;badfs=badmkdir=stat_error=open_error=fail_at=short_at=opens=writes=closes=0;}
int main(void){
 reset();marker=0;assert(instance_memory_accounting("dnsmasq")==0 && opens==0);
 reset();badfs=1;assert(instance_memory_accounting("dnsmasq")==-ENODEV && opens==0);
 reset();stat_error=1;assert(instance_memory_accounting("dnsmasq")==-EACCES && opens==0);
 reset();badmkdir=1;assert(instance_memory_accounting("dnsmasq")==-EPERM && opens==0);
 reset();assert(instance_memory_accounting("dnsmasq")==0 && writes==3 && closes==3);
 assert(!strcmp(paths[0],"/sys/fs/cgroup/cgroup.subtree_control"));
 assert(!strcmp(paths[1],CGROUP_BASEDIR "/cgroup.subtree_control"));
 assert(!strcmp(paths[2],CGROUP_BASEDIR "/dnsmasq/cgroup.subtree_control"));
 for(int i=1;i<=3;i++){reset();fail_at=i;assert(instance_memory_accounting("dnsmasq")==-EBUSY && writes==i && closes==i);}
 for(int i=1;i<=3;i++){reset();open_error=i;assert(instance_memory_accounting("dnsmasq")==-EROFS && writes==i-1 && closes==i-1);}
 reset();char too_long[300];memset(too_long,'x',sizeof(too_long)-1);too_long[sizeof(too_long)-1]=0;
 assert(instance_memory_accounting(too_long)==-ENAMETOOLONG && opens==0);
 assert(instance_enable_memory(too_long)==-ENAMETOOLONG && opens==0);
 reset();short_at=2;assert(instance_memory_accounting("dnsmasq")==-EIO && writes==2 && closes==2);
 puts("14 simulated procd controller cases passed (no real cgroup writes)");
 return 0;
}
