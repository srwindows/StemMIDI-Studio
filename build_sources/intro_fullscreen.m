#import <Cocoa/Cocoa.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#import <mach/mach_time.h>

static double mono(void) {
    mach_timebase_info_data_t t; mach_timebase_info(&t);
    return ((double)mach_absolute_time() * t.numer / t.denom) / 1e9;
}
static NSArray *rect(NSRect r) { return @[@(r.origin.x),@(r.origin.y),@(r.size.width),@(r.size.height)]; }
@interface VideoWindow : NSWindow
@end
@implementation VideoWindow
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return YES; }
@end
@interface Intro : NSObject <NSApplicationDelegate>
@property(nonatomic,strong) NSString *path;
@property(nonatomic,strong) NSString *report;
@property(nonatomic,strong) NSString *ready;
@property(nonatomic) double launch;
@property(nonatomic,strong) NSMutableDictionary *stats;
@property(nonatomic,strong) VideoWindow *window;
@property(nonatomic,strong) AVPlayer *player;
@property(nonatomic,strong) AVPlayerLayer *video;
@property(nonatomic,strong) id timeObserver;
@property(nonatomic) BOOL finished;
@property(nonatomic) BOOL started;
@end
@implementation Intro
- (void)writeReport {
    NSData *d=[NSJSONSerialization dataWithJSONObject:self.stats options:NSJSONWritingPrettyPrinted error:nil];
    [d writeToFile:self.report atomically:YES];
}
- (void)finish:(BOOL)success {
    if (self.finished) return;
    self.finished=YES;
    self.stats[@"video_end"]=@(mono());
    self.stats[@"end_of_media"]=@(success);
    double position=CMTimeGetSeconds(self.player.currentTime); if (isfinite(position)) self.stats[@"position_ms"]=@(position*1000);
    double duration=CMTimeGetSeconds(self.player.currentItem.duration);
    if (isfinite(duration)) self.stats[@"duration_ms"]=@(duration*1000);
    self.stats[@"ready_at_exit"]=@([[NSFileManager defaultManager] fileExistsAtPath:self.ready]);
    self.stats[@"exit"]=@(mono());
    [self.window orderOut:nil];
    [NSApp setPresentationOptions:NSApplicationPresentationDefault];
    [self writeReport];
    exit(success ? 0 : 2);
}
- (void)launchVideo {
    if (self.finished || self.started) return;
    self.started=YES;
    NSScreen *screen=NSScreen.screens.firstObject ?: NSScreen.mainScreen;
    NSRect f=screen.frame;
    [self.window setFrame:f display:YES];
    [NSApp activateIgnoringOtherApps:YES];
    [NSApp setPresentationOptions:NSApplicationPresentationHideDock | NSApplicationPresentationHideMenuBar];
    [self.window makeKeyAndOrderFront:nil];
    [self.window orderFrontRegardless];
    self.stats[@"play_requested"]=@(mono());
    [self.player playImmediatelyAtRate:1.0];
    NSRect w=self.window.frame;
    self.stats[@"screen"]=rect(f); self.stats[@"geometry"]=rect(w);
    self.stats[@"frame_geometry"]=rect(w); self.stats[@"video_geometry"]=rect(self.window.contentView.bounds);
    self.stats[@"frameless"]=@((self.window.styleMask & NSWindowStyleMaskTitled)==0);
    self.stats[@"cover_screen"]=@(NSEqualRects(w,f)&&NSEqualSizes(self.window.contentView.bounds.size,f.size));
    self.stats[@"native_video_only"]=@YES;
    self.stats[@"level"]=@(self.window.level);
    [self writeReport];
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.stats=[@{@"pid":@([[NSProcessInfo processInfo] processIdentifier]),@"start":@(mono()),@"launch":@(self.launch),@"scheduled":@(self.launch+5),@"frames":@0,@"held":@NO,@"renderer":@"AVFoundation"} mutableCopy];
    NSScreen *screen=NSScreen.screens.firstObject ?: NSScreen.mainScreen;
    if (!screen) { [self finish:NO]; return; }
    NSRect frame=screen.frame;
    self.window=[[VideoWindow alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO screen:screen];
    self.window.releasedWhenClosed=NO; self.window.hasShadow=NO;
    self.window.backgroundColor=NSColor.blackColor;
    self.window.level=NSScreenSaverWindowLevel;
    self.window.collectionBehavior=NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
    NSView *view=[[NSView alloc] initWithFrame:NSMakeRect(0,0,frame.size.width,frame.size.height)];
    view.wantsLayer=YES; view.layer.backgroundColor=NSColor.blackColor.CGColor;
    self.window.contentView=view;
    self.player=[AVPlayer playerWithURL:[NSURL fileURLWithPath:self.path]];
    self.player.volume=0.9;
    self.player.automaticallyWaitsToMinimizeStalling=NO;
    self.video=[AVPlayerLayer playerLayerWithPlayer:self.player];
    self.video.frame=view.bounds; self.video.autoresizingMask=kCALayerWidthSizable|kCALayerHeightSizable;
    self.video.videoGravity=AVLayerVideoGravityResizeAspect;
    [view.layer addSublayer:self.video];
    __weak Intro *weakSelf=self;
    self.timeObserver=[self.player addPeriodicTimeObserverForInterval:CMTimeMake(1,30) queue:dispatch_get_main_queue() usingBlock:^(CMTime time) {
        Intro *s=weakSelf; if (!s || !s.started || s.finished || !s.video.readyForDisplay) return;
        if (!s.stats[@"first_frame"]) { s.stats[@"first_frame"]=@(mono()); [s writeReport]; }
        s.stats[@"frames"]=@([s.stats[@"frames"] intValue]+1);
    }];
    [[NSNotificationCenter defaultCenter] addObserverForName:AVPlayerItemDidPlayToEndTimeNotification object:self.player.currentItem queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *n){ [weakSelf finish:YES]; }];
    [[NSNotificationCenter defaultCenter] addObserverForName:AVPlayerItemFailedToPlayToEndTimeNotification object:self.player.currentItem queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *n){ [weakSelf finish:NO]; }];
    // Warm up decoding without making any visible window.
    [NSTimer scheduledTimerWithTimeInterval:0.05 repeats:YES block:^(NSTimer *timer){
        Intro *s=weakSelf;
        if (!s || s.started || s.finished) { [timer invalidate]; return; }
        if (s.player.status==AVPlayerStatusReadyToPlay) {
            [timer invalidate];
            [s.player prerollAtRate:1.0 completionHandler:^(BOOL ready){dispatch_async(dispatch_get_main_queue(),^{s.stats[@"preroll_ready"]=@(ready);});}];
        } else if (s.player.status==AVPlayerStatusFailed) { [timer invalidate]; [s finish:NO]; }
    }];
    double wait=MAX(0.0,self.launch+5.0-mono());
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(wait*NSEC_PER_SEC)),dispatch_get_main_queue(),^{ [weakSelf launchVideo]; });
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)((wait+20)*NSEC_PER_SEC)),dispatch_get_main_queue(),^{ [weakSelf finish:NO]; });
}
@end
int main(int argc,const char *argv[]) {
    @autoreleasepool {
        if(argc!=5)return 64;
        NSApplication *app=NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        Intro *intro=[Intro new];
        intro.path=@(argv[1]); intro.ready=@(argv[2]); intro.report=@(argv[3]); intro.launch=atof(argv[4]);
        app.delegate=intro;
        [app run];
    }
    return 2;
}

