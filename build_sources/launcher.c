#include <mach-o/dyld.h>
#include <limits.h>
#include <libgen.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
int main(int argc,char **argv){
 char self[PATH_MAX], real[PATH_MAX], dir[PATH_MAX], config[PATH_MAX], binary[PATH_MAX];
 uint32_t size=sizeof(self);
 if(_NSGetExecutablePath(self,&size)||!realpath(self,real)) return 70;
 snprintf(dir,sizeof(dir),"%s",real);
 char macos[PATH_MAX];snprintf(macos,sizeof(macos),"%s",dirname(dir));
 snprintf(binary,sizeof(binary),"%s/StemMIDIStudioV467",macos);
 char parent[PATH_MAX];snprintf(parent,sizeof(parent),"%s",macos);
 char root[PATH_MAX];snprintf(root,sizeof(root),"%s",parent);
 for(int i=0;i<4;i++){char part[PATH_MAX];snprintf(part,sizeof(part),"%s",root);snprintf(root,sizeof(root),"%s",dirname(part));}
 snprintf(config,sizeof(config),"%s/configuracion_prueba.env",root);
 FILE *f=fopen(config,"r");if(!f){perror("Configuracion local V467");return 71;}
 char line[8192];
 while(fgets(line,sizeof(line),f)){
  line[strcspn(line,"\r\n")]=0;
  char *eq=strchr(line,'=');if(!eq)continue;*eq++=0;
  const char *value=eq;char expanded[16384]; if(!strncmp(eq,"@ROOT@",6)){snprintf(expanded,sizeof(expanded),"%s%s",root,eq+6);value=expanded;} else if(strstr(eq,"@ROOT@")){char *mark=strstr(eq,"@ROOT@");snprintf(expanded,sizeof(expanded),"%.*s%s%s",(int)(mark-eq),eq,root,mark+6);value=expanded;}
  if(!strncmp(line,"STEMMIDI_",9)||!strcmp(line,"PATH")||!strcmp(line,"HOME")||!strcmp(line,"CFFIXED_USER_HOME")||!strcmp(line,"TMPDIR")||!strcmp(line,"XDG_CACHE_HOME")||!strcmp(line,"PYTHONNOUSERSITE")||!strcmp(line,"PYTHONDONTWRITEBYTECODE")||!strcmp(line,"OPENBLAS_NUM_THREADS")||!strcmp(line,"OMP_NUM_THREADS"))setenv(line,value,1);
 }
 fclose(f);
 // Resolve resources from the actual candidate bundle, not an older sibling.
 char contents[PATH_MAX],resource[PATH_MAX],local[PATH_MAX],native_path[PATH_MAX];
 char copy[PATH_MAX];snprintf(copy,sizeof(copy),"%s",macos);snprintf(contents,sizeof(contents),"%s",dirname(copy));
 snprintf(resource,sizeof(resource),"%s/Resources",contents);
 setenv("STEMMIDI_CANDIDATE_ROOT",macos,1);
 setenv("STEMMIDI_PORTABLE_RESOURCES",resource,1);
 snprintf(local,sizeof(local),"%s/intro_fullscreen",macos);setenv("STEMMIDI_NATIVE_INTRO",local,1);
 snprintf(local,sizeof(local),"%s/Frameworks/vendor/native/bin/fluidsynth",contents);setenv("STEMMIDI_PORTABLE_FLUID_BIN",local,1);
 snprintf(local,sizeof(local),"%s/Frameworks/libfluidsynth.3.dylib",contents);setenv("STEMMIDI_FLUIDSYNTH_LIB",local,1);
 snprintf(local,sizeof(local),"%s/Frameworks/vendor/native/lib/libstemmidi-capture.dylib",contents);setenv("STEMMIDI_SYSTEM_AUDIO_LIBRARY",local,1);
 snprintf(local,sizeof(local),"%s/Frameworks/vendor/native/bin/stemmidi-system-audio",contents);setenv("STEMMIDI_SYSTEM_AUDIO_CAPTURE_BIN",local,1);
 snprintf(local,sizeof(local),"%s/soundfonts/FluidR3_GM.sf2",resource);setenv("STEMMIDI_SOUNDFONT",local,1);setenv("STEMMIDI_COMPOSITOR_SF2",local,1);
 snprintf(native_path,sizeof(native_path),"%s/Frameworks/vendor/native/bin:/usr/bin:/bin:/usr/sbin:/sbin",contents);setenv("PATH",native_path,1);
 setenv("STEMMIDI_DIRECTOR_WORKSPACE_ARTIFACTS","1",1);
 const char *qa=getenv("STEMMIDI_QA_WORKSPACE");
 if(qa&&*qa){setenv("STEMMIDI_WORKSPACE",qa,1);char home[PATH_MAX];snprintf(home,sizeof(home),"%s/home",qa);setenv("HOME",home,1);setenv("CFFIXED_USER_HOME",home,1);char neural[PATH_MAX];snprintf(neural,sizeof(neural),"%s/models/neural_music",qa);setenv("STEMMIDI_NEURAL_MUSIC_HOME",neural,1);}
 const char *bootstrap=getenv("STEMMIDI_BOOTSTRAP_MODELS");
 if(bootstrap&&*bootstrap){
  pid_t child=fork();int status=0;
  if(child==0){execl("/bin/zsh","zsh",bootstrap,(char*)0);_exit(127);}
  if(child<0||waitpid(child,&status,0)<0||!WIFEXITED(status)||WEXITSTATUS(status)!=0){
   fprintf(stderr,"No se pudieron instalar o comprobar los modelos externos V467.\n");return 73;
  }
 }
 const char *engine=getenv("STEMMIDI_ENGINE_ROOT"), *director=getenv("STEMMIDI_DIRECTOR_PYTHON");
 if(engine&&director){
  char path[PATH_MAX],tmp[PATH_MAX];snprintf(path,sizeof(path),"%s/engine_python.txt",engine);snprintf(tmp,sizeof(tmp),"%s/.engine_python_%d",engine,getpid());
  FILE *out=fopen(tmp,"w"); if(!out){perror("Configuracion director");return 74;}
  fprintf(out,"%s\n",director);fclose(out);
  if(rename(tmp,path)!=0){perror("Configuracion director");unlink(tmp);return 74;}
 }
 unsetenv("PYTHONPATH");unsetenv("PYTHONHOME");unsetenv("DYLD_FRAMEWORK_PATH");unsetenv("DYLD_LIBRARY_PATH");unsetenv("QT_PLUGIN_PATH");unsetenv("QT_QPA_PLATFORM_PLUGIN_PATH");
 argv[0]=binary;execv(binary,argv);perror("Ejecutable V467");return 72;
}
