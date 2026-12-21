CC=clang
OUTPUT=com.dortania.opencore-legacy-patcher.privileged-helper
TEAM_ID ?= JTSF46DVCV

all: clean release

release: main.m
	$(CC) -framework Foundation -framework Security -arch x86_64 -arch arm64 -mmacosx-version-min=10.9 -DVALID_CLIENT_TEAM_ID=@\"$(TEAM_ID)\" -o $(OUTPUT) main.m

debug: main.m
	$(CC) -framework Foundation -framework Security -arch x86_64 -arch arm64 -mmacosx-version-min=10.9 -o $(OUTPUT) main.m -DDEBUG

clean:
	/bin/rm -f $(OUTPUT)