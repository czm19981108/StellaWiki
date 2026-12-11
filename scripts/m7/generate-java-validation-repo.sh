#!/usr/bin/env bash
# Usage: bash scripts/m7/generate-java-validation-repo.sh OUTPUT_DIR [FEATURE_COUNT]
set -euo pipefail

output="${1:-stellawiki-m7-java-validation}"
features="${2:-24}"
[[ "$features" =~ ^[1-9][0-9]*$ ]] || { echo "FEATURE_COUNT must be positive" >&2; exit 2; }
[[ ! -e "$output" ]] || { echo "output already exists: $output" >&2; exit 2; }

mkdir -p "$output"/{pilot-api,pilot-service,pilot-data}/src/main/java/com/example/pilot
mkdir -p "$output/pilot-data/src/main/resources/mapper"

cat >"$output/pom.xml" <<'EOF'
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.example</groupId><artifactId>stellawiki-m7-java-validation</artifactId>
  <version>1.0.0-SNAPSHOT</version><packaging>pom</packaging>
  <modules><module>pilot-data</module><module>pilot-service</module><module>pilot-api</module></modules>
  <properties><maven.compiler.release>17</maven.compiler.release></properties>
  <dependencyManagement><dependencies>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-dependencies</artifactId><version>3.3.4</version><type>pom</type><scope>import</scope></dependency>
  </dependencies></dependencyManagement>
</project>
EOF

cat >"$output/pilot-data/pom.xml" <<'EOF'
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion><parent><groupId>com.example</groupId><artifactId>stellawiki-m7-java-validation</artifactId><version>1.0.0-SNAPSHOT</version></parent>
  <artifactId>pilot-data</artifactId><dependencies>
    <dependency><groupId>org.mybatis.spring.boot</groupId><artifactId>mybatis-spring-boot-starter</artifactId><version>3.0.3</version></dependency>
  </dependencies>
</project>
EOF

cat >"$output/pilot-service/pom.xml" <<'EOF'
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion><parent><groupId>com.example</groupId><artifactId>stellawiki-m7-java-validation</artifactId><version>1.0.0-SNAPSHOT</version></parent>
  <artifactId>pilot-service</artifactId><dependencies>
    <dependency><groupId>com.example</groupId><artifactId>pilot-data</artifactId><version>${project.version}</version></dependency>
    <dependency><groupId>org.springframework</groupId><artifactId>spring-context</artifactId></dependency>
  </dependencies>
</project>
EOF

cat >"$output/pilot-api/pom.xml" <<'EOF'
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion><parent><groupId>com.example</groupId><artifactId>stellawiki-m7-java-validation</artifactId><version>1.0.0-SNAPSHOT</version></parent>
  <artifactId>pilot-api</artifactId><dependencies>
    <dependency><groupId>com.example</groupId><artifactId>pilot-service</artifactId><version>${project.version}</version></dependency>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>
    <dependency><groupId>org.springframework.cloud</groupId><artifactId>spring-cloud-starter-openfeign</artifactId><version>4.1.3</version></dependency>
  </dependencies>
</project>
EOF

for number in $(seq -w 1 "$features"); do
  mkdir -p "$output/pilot-data/src/main/java/com/example/pilot/data"
  mkdir -p "$output/pilot-service/src/main/java/com/example/pilot/service"
  mkdir -p "$output/pilot-api/src/main/java/com/example/pilot/api"

  cat >"$output/pilot-data/src/main/java/com/example/pilot/data/Feature${number}Mapper.java" <<EOF
package com.example.pilot.data;
import org.apache.ibatis.annotations.*;
import java.util.Map;
@Mapper
public interface Feature${number}Mapper {
  @Select("select id, name, status from pilot_feature_${number} where id = #{id}")
  Map<String, Object> findById(Long id);
  @Insert("insert into pilot_feature_${number}(id, name, status) values(#{id}, #{name}, 'ACTIVE')")
  int insert(Long id, String name);
  @Update("update pilot_feature_${number} set status = #{status} where id = #{id}")
  int updateStatus(Long id, String status);
  @Delete("delete from pilot_feature_${number} where id = #{id}")
  int deleteById(Long id);
}
EOF

  cat >"$output/pilot-service/src/main/java/com/example/pilot/service/Feature${number}Service.java" <<EOF
package com.example.pilot.service;
import com.example.pilot.data.Feature${number}Mapper;
import org.springframework.stereotype.Service;
import java.util.Map;
@Service
public class Feature${number}Service {
  private final Feature${number}Mapper mapper;
  public Feature${number}Service(Feature${number}Mapper mapper) { this.mapper = mapper; }
  public Map<String, Object> find(Long id) { return mapper.findById(id); }
  public int create(Long id, String name) { return mapper.insert(id, name); }
  public int activate(Long id) { return mapper.updateStatus(id, "ACTIVE"); }
  public int remove(Long id) { return mapper.deleteById(id); }
}
EOF

  cat >"$output/pilot-api/src/main/java/com/example/pilot/api/Feature${number}Controller.java" <<EOF
package com.example.pilot.api;
import com.example.pilot.service.Feature${number}Service;
import org.springframework.web.bind.annotation.*;
import java.util.Map;
@RestController
@RequestMapping("/api/features/${number}")
public class Feature${number}Controller {
  private final Feature${number}Service service;
  public Feature${number}Controller(Feature${number}Service service) { this.service = service; }
  @GetMapping("/{id}")
  public Map<String, Object> find(@PathVariable Long id) { return service.find(id); }
  @PostMapping
  public int create(@RequestParam Long id, @RequestParam String name) { return service.create(id, name); }
  @PutMapping("/{id}/activate")
  public int activate(@PathVariable Long id) { return service.activate(id); }
  @DeleteMapping("/{id}")
  public int remove(@PathVariable Long id) { return service.remove(id); }
}
EOF

  if (( 10#$number % 2 == 0 )); then
    cat >"$output/pilot-data/src/main/resources/mapper/Feature${number}HistoryMapper.xml" <<EOF
<?xml version="1.0" encoding="UTF-8" ?>
<mapper namespace="com.example.pilot.data.Feature${number}HistoryMapper">
  <select id="listRecent" resultType="map">select id, feature_id, action from pilot_feature_${number}_history where feature_id = #{featureId}</select>
  <insert id="append">insert into pilot_feature_${number}_history(feature_id, action) values(#{featureId}, #{action})</insert>
</mapper>
EOF
  fi
done

cat >"$output/.gitignore" <<'EOF'
target/
.idea/
*.iml
EOF

cat >"$output/README.md" <<EOF
# StellaWiki M7 Java validation repository

Synthetic Maven multi-module repository for repeatable StellaWiki validation.

- feature groups: $features
- expected Maven modules: pilot-data, pilot-service, pilot-api
- expected Spring components: $((features * 3))
- expected HTTP endpoints: $((features * 4))
- expected annotation SQL statements: $((features * 4))
- expected XML mapper statements: $(((features / 2) * 2))
- includes Spring MVC, Service, MyBatis annotation SQL, Mapper XML and OpenFeign dependency metadata

The repository contains synthetic code only and no credentials or business data.
EOF

echo "generated: $output"
find "$output" -type f | wc -l | awk '{print "files=" $1}'
